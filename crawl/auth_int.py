"""
유권해석 수집 → tb_auth_int_dts CSV (+ 본문 수집 실패 → tb_auth_int_clct_fail CSV)

  full 전용: 목록 전체 (해석일자가 없거나 등록이 늦는 건이 있어 날짜 범위 증분은 신뢰할 수 없음)
  중단(예외 → 적재 안 함): 목록 조회 실패(totalCnt 또는 페이지 하나라도) / 본문 연속 실패 MAX_CONSECUTIVE_FAIL 건
  적재는 load_csv.run_dts
"""
from __future__ import annotations

import asyncio
import re
import sys
import time
import traceback
from urllib.parse import parse_qs, urlparse

from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from tqdm import tqdm

from common.csv_writer import CsvWriter
from common.http_client import fetch_xml, make_async_client, RETRYABLE
from common.logger import JobLogger
from common.utils import date_convert, fmt_elapsed, run_dir
from common.xml_parser import get_tag_value, parse_xml_string

TABLE = 'tb_auth_int_dts'
FAIL_TABLE = 'tb_auth_int_clct_fail'

MAX_CONSECUTIVE_FAIL = 500       # 연속 실패가 이만큼 쌓이면 중단 (코드 오류·API 차단 시 전체를 헛돌지 않도록)

# 유권해석 목록 API target (comDto.java authTg 순서)
AUTHINT_TARGETS = [
    'moelCgmExpc',     # 고용노동부
    'molitCgmExpc',    # 국토교통부
    'mofCgmExpc',      # 해양수산부
    'moisCgmExpc',     # 행정안전부
    'meCgmExpc',       # 환경부
    'kcsCgmExpc',      # 관세청
    'molegCgmExpc',    # 법제처
]

# TB_유권해석내역 컬럼 순서 (공통 4컬럼 inpt_*/chg_* 는 적재 단계에서 채움)
HEADERS = ['AUTH_INT_SEQ', 'AGND_NO', 'AGND_NM', 'AUTH_INT_YMD', 'INST_NM', 'FILE_CTXT', 'PARAM_ID', 'RELT_LAW_NM']
# 본문 수집 실패 (수집일자는 적재 단계에서 채움). AUTH_INT_SEQ = 상세링크의 ID 값
FAIL_HEADERS = ['AUTH_INT_SEQ', 'PARAM_ID', 'URL_PATH_NM', 'ERR_NM', 'ERR_CTXT']


def _make_list_url(api_list_url: str, target: str) -> str:
    base = re.sub(r'[?&]target=[^&]*', '', api_list_url)
    sep = '&' if '?' in base else '?'
    return f'{base}{sep}target={target}'


def _con_base(api_con_path: str) -> str:
    parsed = urlparse(api_con_path)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


def _adjust_link(link: str, con_base: str) -> str:
    link = link.replace('&type=HTML', '&type=XML')
    if 'type=' not in link:
        link += '&type=XML'
    return link.replace('/DRF/lawService.do', con_base)


def _link_id(url: str) -> str:
    """상세링크의 ID 파라미터 (= 법령해석일련번호). 없으면 '' → 적재 시 실패 기록에서 제외(경고)"""
    return parse_qs(urlparse(url).query).get('ID', [''])[0]


def _parse_detail(root, target: str) -> list:
    seq = get_tag_value(root, '법령해석일련번호')
    if not seq:
        raise ValueError('본문에 법령해석일련번호 없음')

    qpt = get_tag_value(root, '질의요지')
    for marker in ('<table', '<html'):
        idx = qpt.lower().find(marker)
        if idx != -1:
            qpt = qpt[:idx]
    qpt = qpt.replace('<!DOCTYPE html>', '')

    file_ctxt = re.sub(
        r'\s+', ' ',
        f"{qpt} {get_tag_value(root, '회답')} {get_tag_value(root, '이유')}"
    ).strip()
    file_ctxt = file_ctxt.replace('<질의요지>', '')

    # 관련법령: 「」 제거, 줄바꿈·'/'·',' 로 섞여 있는 구분자를 ', ' 하나로 통일
    relt_law_nm = get_tag_value(root, '관련법령').replace('「', '').replace('」', '')
    relt_law_nm = ', '.join(s.strip() for s in re.split(r'[\n/,]', relt_law_nm) if s.strip())

    return [
        seq,
        get_tag_value(root, '안건번호'),
        get_tag_value(root, '안건명'),
        date_convert(get_tag_value(root, '해석일자')),
        get_tag_value(root, '해석기관명'),
        file_ctxt,
        target,
        relt_law_nm,
    ]


async def _fetch_list(client, list_url: str, target: str, con_base: str, logger) -> list:
    """목록 전체. totalCnt·페이지 하나라도 실패하면 예외 (목록이 빠지면 실패 기록에도 안 남으므로)"""
    first_root = parse_xml_string(await fetch_xml(client, f'{list_url}&page=1&display=100'))
    cnt_el = first_root.find('.//totalCnt')
    if cnt_el is None:
        raise RuntimeError(f'[auth_int/{target}] 응답에 totalCnt 없음')

    total_cnt = int(cnt_el.text.strip())
    total_pages = total_cnt // 100 + 1
    logger.info(f'[auth_int/{target}] totalCnt={total_cnt}, pages={total_pages}')

    metas = []
    for page in range(1, total_pages + 1):
        page_root = parse_xml_string(await fetch_xml(client, f'{list_url}&page={page}&display=100'))
        for el in page_root.findall('.//법령해석상세링크'):
            link = (el.text or '').strip()
            if link:
                metas.append({'url_path_nm': _adjust_link(link, con_base), 'target': target})
    return metas


async def run(cfg: dict, ymd: str, logger: JobLogger, test_urls: list = None, target: str = None):
    csv_dir = run_dir(cfg['csv_path'], ymd, 'full')
    csv_dir.mkdir(parents=True, exist_ok=True)

    verify_ssl = (cfg['env'] != 'dev')
    con_base = _con_base(cfg['api_con_path'])
    start_time = time.time()

    seen: dict = {}                          # 법령해석일련번호 → target (PK 가 일련번호 단독이므로 전 target 공통)
    dup_cross = 0                            # 다른 target 에서 이미 나온 일련번호 (나중 것은 버려짐)
    all_fails = []
    seen_error_types = set()                 # 에러 종류별 첫 발생만 Traceback 기록
    consecutive_fail = 0
    aborted = False

    async with make_async_client(verify_ssl=verify_ssl) as client:

        # 1. 목록 (전 target 목록을 먼저 다 받음 → 하나라도 실패하면 본문 수집 전에 중단)
        if test_urls:
            target = target or AUTHINT_TARGETS[0]
            metas = [{'url_path_nm': u, 'target': target} for u in test_urls]
            logger.info(f'[auth_int/{target}] 테스트 URL {len(metas)}건 지정')
        else:
            metas = []
            for t in AUTHINT_TARGETS:
                list_url = _make_list_url(cfg['api_list_url'], t)
                logger.info(f'[auth_int/{t}] 목록 조회: {list_url}')
                t_metas = await _fetch_list(client, list_url, t, con_base, logger)
                logger.info(f'[auth_int/{t}] 대상: {len(t_metas)}건')
                metas.extend(t_metas)
        uniq = list({m['url_path_nm']: m for m in metas}.values())    # 목록 페이지 간 중복 링크 제거
        if len(uniq) != len(metas):
            logger.warning(f'[auth_int] 목록 중복 링크 {len(metas) - len(uniq):,}건 제외')
        metas = uniq
        total = len(metas)
        logger.info(f'[auth_int] 본문 대상 전체: {total:,}건')

        # 목록이 끝까지 성공한 뒤에 CSV 생성 (목록 실패 시 이번 CSV 자체가 없어 적재 불가)
        writer = CsvWriter(TABLE, csv_dir, HEADERS, cfg['batch_size'], ymd, logger)
        fail_writer = CsvWriter(FAIL_TABLE, csv_dir, FAIL_HEADERS, cfg['batch_size'], ymd, logger)

        try:
            # 2. 본문 (병렬)
            @retry(
                stop=stop_after_attempt(3),
                wait=wait_exponential(multiplier=1, min=2, max=10),
                retry=retry_if_exception_type(RETRYABLE),
                reraise=True,
            )
            async def _fetch_and_parse(url: str):
                return parse_xml_string(await fetch_xml(client, url))

            q: asyncio.Queue = asyncio.Queue()
            for m in metas:
                q.put_nowait(m)

            done_count = 0
            logged_pct: set = set()
            with tqdm(total=total, desc='[auth_int]', unit='건', disable=not sys.stderr.isatty()) as pbar:

                async def worker():
                    nonlocal done_count, dup_cross, consecutive_fail, aborted
                    while not aborted:
                        try:
                            meta = q.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                        try:
                            row = _parse_detail(await _fetch_and_parse(meta['url_path_nm']), meta['target'])
                            if row[0] not in seen:
                                seen[row[0]] = meta['target']
                                writer.put(row)
                            elif seen[row[0]] != meta['target']:
                                dup_cross += 1
                            consecutive_fail = 0
                        except Exception as exc:
                            all_fails.append(meta)
                            fail_writer.put([_link_id(meta['url_path_nm']), meta['target'], meta['url_path_nm'],
                                             type(exc).__name__, str(exc)])
                            consecutive_fail += 1
                            logger.log_link_fail(meta['url_path_nm'], f'{type(exc).__name__}: {exc}', done_count, total)
                            if type(exc).__name__ not in seen_error_types:
                                seen_error_types.add(type(exc).__name__)
                                logger.error(f'[auth_int] 첫 {type(exc).__name__} 발생 ({meta["url_path_nm"]})\n{traceback.format_exc()}')
                            if consecutive_fail >= MAX_CONSECUTIVE_FAIL and not aborted:
                                aborted = True
                                logger.error(f'[auth_int] 연속 실패 {consecutive_fail}건 → 수집 중단 (위 Traceback 확인)')
                        finally:
                            done_count += 1
                            pbar.update(1)
                            pbar.set_postfix({'실패': len(all_fails)})
                            milestone = (done_count * 100 // total) // 10 * 10
                            if milestone and milestone not in logged_pct:
                                logged_pct.add(milestone)
                                logger.info(f'[auth_int] 진행: {done_count:,}/{total:,}건 ({milestone}%) | 실패: {len(all_fails)}건')

                await asyncio.gather(*[worker() for _ in range(cfg['concurrency'])])
        finally:
            writer.close()
            fail_writer.close()

    elapsed = fmt_elapsed(time.time() - start_time)
    if all_fails:
        logger.save_final_fails(all_fails, elapsed)
    if aborted:                              # 예외로 종료 → 적재로 넘어가지 않음
        raise RuntimeError(f'[auth_int] 연속 실패로 중단 ({done_count:,}/{total:,}건 처리, 실패 {len(all_fails):,}건)')
    if dup_cross:
        logger.warning(f'[auth_int] 다른 기관 target 에서 같은 법령해석일련번호 {dup_cross:,}건 → 먼저 수집된 것만 저장 (PK 단독 키 확인 필요)')
    logger.info(f'[완료] auth_int | 수집: {total - len(all_fails):,}/{total:,}건 | 실패: {len(all_fails):,}건 | 소요: {elapsed}'
                f' | {TABLE}: {writer.total_rows:,}건/{writer.file_count}개')
