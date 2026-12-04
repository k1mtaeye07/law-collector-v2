"""
결정례 수집 → tb_dcsn_dts CSV (+ 본문 수집 실패 → tb_dcsn_clct_fail CSV)

  full 전용: 13개 기관 목록 전체 (의결일자가 없거나 기관마다 날짜 검색 지원이 달라 날짜 범위 증분은 신뢰할 수 없음)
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

TABLE = 'tb_dcsn_dts'
FAIL_TABLE = 'tb_dcsn_clct_fail'

MAX_CONSECUTIVE_FAIL = 500       # 연속 실패가 이만큼 쌓이면 중단 (코드 오류·API 차단 시 전체를 헛돌지 않도록)

# TB_결정내역 컬럼 순서 (공통 4컬럼 inpt_*/chg_* 는 적재 단계에서 채움)
HEADERS = ['DCSNST_ID', 'PARAM_ID', 'DCSNST_SEQ', 'INST_NM', 'ITEM_NO', 'ITEM_NM', 'DCSN_YMD', 'DCSN_CTXT']
# 본문 수집 실패 (수집일자는 적재 단계에서 채움). DCSNST_SEQ = 상세링크의 ID 값, DCSNST_ID = target + ID
FAIL_HEADERS = ['DCSNST_ID', 'PARAM_ID', 'DCSNST_SEQ', 'URL_PATH_NM', 'ERR_NM', 'ERR_CTXT']

# comDto.java dcaseTg / dcasNm 순서 그대로 대응
# DeCase.java switch-case에 없는 eiac, kcc는 default 태그 사용
DCASE_TAG_MAP = {
    'ppc':             {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '안건명', 'cs_no': '안건번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
    'eiac':            {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '사건명', 'cs_no': '사건번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
    'ftc':             {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '사건명', 'cs_no': '사건번호', 'dec_dt': '결정일자', 'jm': '주문',    'eu': '이유'},
    'nhrck':           {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '사건명', 'cs_no': '사건번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
    'acr':             {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '제목',   'cs_no': '의안번호', 'dec_dt': '의결일',   'jm': '주문',    'eu': '이유'},
    'fsc':             {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '안건명', 'cs_no': '의결번호', 'dec_dt': '의결일자', 'jm': '조치내용', 'eu': '조치이유'},
    'kcc':             {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '사건명', 'cs_no': '사건번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
    'iaciac':          {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '사건',   'cs_no': '사건번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
    'ttSpecialDecc':   {'srno': '특별행정심판재결례일련번호', 'linkkey': '행정심판재결례상세링크', 'cs_nm': '사건명', 'cs_no': '사건번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
    'ecc':             {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '사건명', 'cs_no': '의결번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
    'sfc':             {'srno': '결정문일련번호',            'linkkey': '결정문상세링크',         'cs_nm': '안건명', 'cs_no': '의결번호', 'dec_dt': '의결일자', 'jm': '조치내용', 'eu': '조치이유'},
    'kmstSpecialDecc': {'srno': '특별행정심판재결례일련번호', 'linkkey': '행정심판재결례상세링크', 'cs_nm': '사건명', 'cs_no': '사건번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
    'decc':            {'srno': '행정심판례일련번호',        'linkkey': '행정심판례상세링크',     'cs_nm': '사건명', 'cs_no': '사건번호', 'dec_dt': '의결일자', 'jm': '주문',    'eu': '이유'},
}

# comDto.java dcaseTg / dcasNm 1:1 매핑 (INST_NM)
DCASE_NAMES = {
    'ppc':             '개인정보보호위원회',
    'eiac':            '고용보험심사위원회',
    'ftc':             '공정거래위원회',
    'nhrck':           '국가인권위원회',
    'acr':             '국민권익위원회',
    'fsc':             '금융위원회',
    'kcc':             '방송미디어통신위원회',
    'iaciac':          '산업재해보상보험재심사위원회',
    'ttSpecialDecc':   '조세심판원 특별행정심판재결례',
    'ecc':             '중앙환경분쟁조정위원회',
    'sfc':             '증권선물위원회',
    'kmstSpecialDecc': '해양안전심판원 특별행정심판재결례',
    'decc':            '행정심판례',
}


def _make_list_url(api_list_url: str, target: str) -> str:
    base = re.sub(r'[?&]target=[^&]*', '', api_list_url)
    sep = '&' if '?' in base else '?'
    return f"{base}{sep}target={target}"


def _con_base(api_con_path: str) -> str:
    parsed = urlparse(api_con_path)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


def _adjust_link(link: str, con_base: str) -> str:
    link = link.replace('&type=HTML', '&type=XML')
    if 'type=' not in link:
        link += '&type=XML'
    return link.replace('/DRF/lawService.do', con_base)


def _link_id(url: str) -> str:
    """상세링크의 ID 파라미터 (= 결정문일련번호). 없으면 '' → 적재 시 실패 기록에서 제외(경고)"""
    return parse_qs(urlparse(url).query).get('ID', [''])[0]


async def _fetch_list(client, list_url: str, target: str, con_base: str, tags: dict, logger) -> list:
    """목록 전체. totalCnt·페이지 하나라도 실패하면 예외 (목록이 빠지면 실패 기록에도 안 남으므로)"""
    root = parse_xml_string(await fetch_xml(client, list_url))
    cnt_el = root.find('.//totalCnt')
    if cnt_el is None:
        raise RuntimeError(f'[de_case/{target}] 응답에 totalCnt 없음')

    total_cnt = int(cnt_el.text.strip())
    if target == 'nhrck':
        page_count = total_cnt + 1
        disp = 1
    else:
        page_count = total_cnt // 100 + 1
        disp = 100
    logger.info(f'[de_case/{target}] totalCnt={total_cnt}, pages={page_count}')

    metas = []
    for page in range(1, page_count + 1):
        page_root = parse_xml_string(await fetch_xml(client, f'{list_url}&page={page}&display={disp}&sort=ddes'))
        for link_el in page_root.findall(f".//{tags['linkkey']}"):
            link = (link_el.text or '').strip()
            if link:
                metas.append({'url_path_nm': _adjust_link(link, con_base), 'target': target})
    return metas


def _parse_detail(root, target: str) -> list:
    tags = DCASE_TAG_MAP[target]
    seq = get_tag_value(root, tags['srno'])
    if not seq:
        raise ValueError(f"본문에 {tags['srno']} 없음")

    dcsn_ctxt = re.sub(
        r'\s+', ' ',
        f"{get_tag_value(root, tags['jm'])} {get_tag_value(root, tags['eu'])}"
    ).strip()

    return [
        f'{target}{seq}',                                   # DCSNST_ID = target + 결정문일련번호 (구분자 없음)
        target,
        seq,
        DCASE_NAMES[target],
        get_tag_value(root, tags['cs_no']),
        get_tag_value(root, tags['cs_nm']),
        date_convert(get_tag_value(root, tags['dec_dt'])),
        dcsn_ctxt,
    ]


async def run(cfg: dict, ymd: str, logger: JobLogger, test_urls: list = None, target: str = None):
    """target 지정 시 그 기관만 (테스트용: 적재하면 다른 기관의 수집실패 기록이 해소로 삭제됨)"""
    if test_urls and not target:
        raise ValueError('--test-urls 는 --target 과 함께 지정 (예: --target ppc)')
    if target and target not in DCASE_TAG_MAP:
        raise ValueError(f'알 수 없는 target: {target} (가능: {list(DCASE_TAG_MAP)})')

    csv_dir = run_dir(cfg['csv_path'], ymd, 'full')
    csv_dir.mkdir(parents=True, exist_ok=True)

    verify_ssl = (cfg['env'] != 'dev')
    con_base = _con_base(cfg['api_con_path'])
    start_time = time.time()

    seen: set = set()
    all_fails = []
    seen_error_types = set()                 # 에러 종류별 첫 발생만 Traceback 기록
    consecutive_fail = 0
    aborted = False

    async with make_async_client(verify_ssl=verify_ssl) as client:

        # 1. 목록 (전 기관 목록을 먼저 다 받음 → 하나라도 실패하면 본문 수집 전에 중단)
        if test_urls:
            metas = [{'url_path_nm': u, 'target': target} for u in test_urls]
            logger.info(f'[de_case/{target}] 테스트 URL {len(metas)}건 지정')
        else:
            metas = []
            for t in ([target] if target else DCASE_TAG_MAP):
                list_url = _make_list_url(cfg['api_list_url'], t)
                logger.info(f'[de_case/{t}] 목록 조회: {list_url}')
                t_metas = await _fetch_list(client, list_url, t, con_base, DCASE_TAG_MAP[t], logger)
                logger.info(f'[de_case/{t}] 대상: {len(t_metas)}건')
                metas.extend(t_metas)
        uniq = list({m['url_path_nm']: m for m in metas}.values())    # 목록 페이지 간 중복 링크 제거
        if len(uniq) != len(metas):
            logger.warning(f'[de_case] 목록 중복 링크 {len(metas) - len(uniq):,}건 제외')
        metas = uniq
        total = len(metas)
        logger.info(f'[de_case] 본문 대상 전체: {total:,}건')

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
            with tqdm(total=total, desc='[de_case]', unit='건', disable=not sys.stderr.isatty()) as pbar:

                async def worker():
                    nonlocal done_count, consecutive_fail, aborted
                    while not aborted:
                        try:
                            meta = q.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                        try:
                            row = _parse_detail(await _fetch_and_parse(meta['url_path_nm']), meta['target'])
                            if row[0] not in seen:
                                seen.add(row[0])
                                writer.put(row)
                            consecutive_fail = 0
                        except Exception as exc:
                            all_fails.append(meta)
                            link_id = _link_id(meta['url_path_nm'])
                            fail_writer.put([f"{meta['target']}{link_id}" if link_id else '', meta['target'], link_id,
                                             meta['url_path_nm'], type(exc).__name__, str(exc)])
                            consecutive_fail += 1
                            logger.log_link_fail(meta['url_path_nm'], f'{type(exc).__name__}: {exc}', done_count, total)
                            if type(exc).__name__ not in seen_error_types:
                                seen_error_types.add(type(exc).__name__)
                                logger.error(f'[de_case] 첫 {type(exc).__name__} 발생 ({meta["url_path_nm"]})\n{traceback.format_exc()}')
                            if consecutive_fail >= MAX_CONSECUTIVE_FAIL and not aborted:
                                aborted = True
                                logger.error(f'[de_case] 연속 실패 {consecutive_fail}건 → 수집 중단 (위 Traceback 확인)')
                        finally:
                            done_count += 1
                            pbar.update(1)
                            pbar.set_postfix({'실패': len(all_fails)})
                            milestone = (done_count * 100 // total) // 10 * 10
                            if milestone and milestone not in logged_pct:
                                logged_pct.add(milestone)
                                logger.info(f'[de_case] 진행: {done_count:,}/{total:,}건 ({milestone}%) | 실패: {len(all_fails)}건')

                await asyncio.gather(*[worker() for _ in range(cfg['concurrency'])])
        finally:
            writer.close()
            fail_writer.close()

    elapsed = fmt_elapsed(time.time() - start_time)
    if all_fails:
        logger.save_final_fails(all_fails, elapsed)
    if aborted:                              # 예외로 종료 → 적재로 넘어가지 않음
        raise RuntimeError(f'[de_case] 연속 실패로 중단 ({done_count:,}/{total:,}건 처리, 실패 {len(all_fails):,}건)')
    logger.info(f'[완료] de_case | 수집: {total - len(all_fails):,}/{total:,}건 | 실패: {len(all_fails):,}건 | 소요: {elapsed}'
                f' | {TABLE}: {writer.total_rows:,}건/{writer.file_count}개')
