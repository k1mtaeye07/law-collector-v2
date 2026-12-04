# law-collector-v2

국가법령정보 Open API(law.go.kr, XML)에서 법령·유권해석·결정례를 받아 PostgreSQL에 적재하는 수집기입니다.
법령은 조·항 단위로 본문을 나눠 저장하고, 조·항이 바뀔 때마다 개정이력(amendment / anomaly)을 남깁니다.
v1 코드는 law-collector-v1 레포에 있습니다.

## 실행

`config.yml.sample`을 `config.yml`로 복사해 환경에 맞게 고친 뒤 실행합니다. `<env>`는 dev / stg / law / prod 중 하나입니다.

```
python main.py all  <env>                            # 전체: 법령 → 유권해석 → 결정례 (각각 수집 후 적재)
python main.py incr <env> --efyd YYYYMMDD~YYYYMMDD   # 증분: 법령만, 시행일자 범위
```

평소에는 위 두 명령만 쓰면 됩니다. 시간이 오래 걸리니 백그라운드로 돌리는 게 편합니다.

```
nohup python3 main.py all <env> > all_$(date +%Y%m%d_%H%M).out 2>&1 &
```

### 하나씩 따로 돌릴 때

수집(CSV 생성)과 적재(DB 반영)가 나뉘어 있어서, 수집이 끝난 뒤 `load`를 따로 실행해야 DB에 들어갑니다.

```
python main.py law_list   <env> [--efyd YYYYMMDD~YYYYMMDD]   # 법령 목록 (--efyd 를 주면 incr 폴더)
python main.py law_detail <env> --mode full|incr             # 법령 본문
python main.py auth_int   <env>                              # 유권해석 전체
python main.py de_case    <env>                              # 결정례 전체
python main.py load       <env> --mode full|incr --job law|auth_int|de_case [--ymd YYYYMMDD]
```

예를 들어 유권해석만 수집부터 적재까지 한 번에 돌리려면 이렇게 합니다. 결정례는 `auth_int` 자리를 `de_case`로 바꾸면 됩니다.

```
nohup sh -c "python3 main.py auth_int stg && python3 main.py load stg --mode full --job auth_int --ymd $(date +%Y%m%d)" > auth_int_$(date +%Y%m%d_%H%M).out 2>&1 &
```

`--ymd`를 생략하면 오늘 날짜 폴더의 CSV를 적재합니다. 수집이 자정을 넘겨 끝났다면 수집을 시작한 날짜를 꼭 지정하세요.
유권해석·결정례는 full만 지원하므로 `load`할 때도 `--mode full`만 받습니다.

### 운영 스케줄 (crontab 예시)

일~금은 법령 증분(전날~당일 시행분), 토요일 새벽은 전체 수집입니다. 경로는 서버에 맞게 바꾸고, crontab 안에서는 `%`를 `\%`로 써야 합니다.

```
# 일~금 23:30 증분
30 23 * * 0-5  cd /설치경로 && python3 main.py incr stg --efyd $(date -d yesterday +\%Y\%m\%d)~$(date +\%Y\%m\%d) > logs/incr_$(date +\%Y\%m\%d).out 2>&1
# 토 01:00 전체 (금→토 넘어간 새벽)
0 1 * * 6      cd /설치경로 && python3 main.py all stg > logs/all_$(date +\%Y\%m\%d).out 2>&1
```

금요일 증분이 끝나기 전에 토요일 전체가 시작되지 않도록 간격을 충분히 두세요.

### 출력 위치

- CSV: `{csv_path}/{실행일}/{full|incr}/`
- 로그: `{logs_path}/{실행일}/{full|incr}/`
- 실행할 때마다 어제 이전 날짜의 CSV 폴더는 지워집니다. 로그는 남습니다.
- 필요 패키지: httpx, tenacity, tqdm, pyyaml, psycopg2 (lxml이 있으면 사용)

## 구조

```
main.py              실행 진입점
crawl/law_list.py    법령 목록 수집
crawl/law_detail.py  법령 본문 수집·파싱
crawl/auth_int.py    유권해석 수집·파싱
crawl/de_case.py     결정례 수집·파싱
load_csv.py          CSV → DB 적재 절차
db/connection.py     DB 접속, 테이블·컬럼 점검
db/law_sql.py        법령 테이블 정의, 적재·이력 판별 SQL
db/dts_sql.py        유권해석·결정례 테이블 정의, 적재 SQL
db/ddl/              직접 관리하는 테이블 DDL (수집실패, 유권해석·결정례)
common/              config, 로거, CSV writer, HTTP, XML 파싱, 해시·태그 추출
```

## 테이블

모든 테이블에는 공통 컬럼 `inpt_pgm_id`, `inpt_dt`, `chg_pgm_id`, `chg_dt`가 있습니다. 프로그램ID에는 DB에 쓰는 파일명(확장자 제외, 예: `load_csv`)이 들어갑니다.

**법령**

| 테이블 | PK | 내용 |
|---|---|---|
| tb_law_bas | law_enfc_id | 법령 기본 (law_enfc_id = 법령일련번호+시행일자) |
| tb_law_atcl_bas | law_enfc_id, law_brch_no | 조 (law_brch_no = 조번호 4자리 + 가지번호 3자리) |
| tb_law_para_bas | law_enfc_id, law_brch_no, para_no | 항 |
| tb_law_atcl_amnd_hst | law_atcl_hsid | 조 개정이력 |
| tb_law_para_amnd_hst | law_para_hsid | 항 개정이력 |

**유권해석·결정례**

| 테이블 | PK | 내용 |
|---|---|---|
| tb_auth_int_dts | auth_int_seq | 유권해석 (본문 = 질의요지 + 회답 + 이유) |
| tb_dcsn_dts | dcsnst_id | 결정례 (dcsnst_id = target + 결정문일련번호, 예: ppc9759) |

두 테이블은 PK를 뺀 데이터 컬럼이 모두 NULL 허용입니다. API 원문에 해석일자·안건번호 같은 값이 빠진 건이 많기 때문입니다.

**수집실패**

| 테이블 | PK | 내용 |
|---|---|---|
| tb_law_clct_fail | law_enfc_id | 법령 본문 수집 실패 |
| tb_auth_int_clct_fail | auth_int_seq | 유권해석 본문 수집 실패 |
| tb_dcsn_clct_fail | dcsnst_id | 결정례 본문 수집 실패 |

세 테이블 모두 규칙이 같습니다. 대상 1건당 1행만 두고, 다음 수집에서 성공하면 지웁니다. 계속 실패하면 최종 실패일자(`clct_ymd`)와 오류 내용만 갱신하고, 처음 실패한 시각은 `inpt_dt`에 그대로 남깁니다.
유권해석·결정례 실패 건의 키는 상세링크의 `ID` 값으로 만듭니다.
수집실패·유권해석·결정례 테이블 DDL은 `db/ddl/`에 있습니다.

## 적재 방식

적재는 대상별로 하나의 트랜잭션입니다. 중간에 실패하면 전부 ROLLBACK되어 DB는 바뀌지 않습니다.

### 법령 (load_csv.run)

1. CSV를 임시테이블에 올립니다.
2. bas를 바꾸기 전에 anomaly를 찾습니다. 같은 PK인데 이번 본문해시가 DB 값과 다르면 이력에 넣습니다.
3. bas를 반영합니다.
   - full: bas 3종을 TRUNCATE하고 이번에 성공한 것만 넣습니다. 수집에 실패한 법령은 빠집니다.
   - incr: UPSERT합니다(값이 바뀐 행만 update). 새 현행이 들어온 법령은 이전 '현행' 행을 '연혁'으로 바꿉니다.
4. 같은 조(항)의 인접 연혁끼리 본문해시가 다르면 amendment 이력을 넣습니다.
5. 수집실패 테이블을 반영합니다. full이면 이번에 실패하지 않은 건을 모두 지우고, incr이면 이번에 성공한 건만 지운 뒤 이번 실패를 upsert합니다.
6. 새로 들어간 이력은 `{logs_path}/{ymd}/{mode}/load_hst_*.log`에 건별로 남깁니다.

이력은 `ON CONFLICT DO NOTHING`이라 여러 번 돌려도 새로 생긴 것만 들어갑니다. 개정이력과 수집실패 테이블은 TRUNCATE하지 않습니다.

### 유권해석·결정례 (load_csv.run_dts)

해석일자·의결일자가 없는 건이 있고 무엇이 최신인지 판단할 기준도 없어서, 증분 없이 full로만 돕니다. 스케줄상으로는 토요일 `all`에서만 실행됩니다.

1. 내역 테이블은 UPSERT합니다. 값이 바뀐 행만 update되고 그때 `chg_dt`가 갱신됩니다. TRUNCATE는 하지 않습니다.
2. 수집실패 테이블은 이번에 실패하지 않은 건을 모두 지운 뒤 이번 실패를 upsert합니다.

`all`에서 법령·유권해석·결정례 중 하나가 실패해도 나머지는 계속 진행합니다. 대신 마지막에 실패한 작업을 알리고 종료코드 1로 끝납니다.

### 수집을 멈추는 경우 (적재하지 않음)

법령·유권해석·결정례 모두 같습니다.

- 목록 조회가 실패했을 때 (totalCnt나 페이지가 하나라도 실패)
- 본문이 연속으로 500건 실패했을 때 (각 크롤러의 `MAX_CONSECUTIVE_FAIL`)

목록이 하나라도 빠지면 수집실패 기록이 해소로 잘못 지워질 수 있어서 아예 멈추게 했습니다.

## 운영할 때 주의할 점

- 개정이력이 어떤 기준으로 쌓이는지는 [docs/개정이력_판별방법.md](docs/개정이력_판별방법.md)에 정리해 두었습니다.
- **해시 규칙은 바꾸면 안 됩니다.** 본문해시(재료 구성·순서, `get_tag` 공백 정리, `normalize_text`, sha256)와 이력 PK 해시(재료 순서, `|` 구분자, NULL→'')를 운영 적재 후에 바꾸면 모든 조·항이 변경으로 잡히고 이력이 중복으로 쌓입니다.
- 처음 적재할 때는 전체 연혁의 인접 쌍이 한꺼번에 amendment로 기록됩니다. 이때 `detected_dt`는 실제 개정 시점이 아닙니다.
- anomaly는 증분으로는 거의 잡히지 않습니다. 본문이 안 바뀐 법령은 조회 대상이 아니라서, 주 1회 전체 수집에서 잡힙니다.
- 법령 full 적재는 bas 3종을 새로 넣기 때문에 `inpt_dt`가 매주 실행 시각으로 바뀝니다.
- DB timezone이 UTC로 되어 있으면 `inpt_dt`·`chg_dt`·`detected_dt`가 KST보다 9시간 어긋납니다. precheck가 경고를 띄웁니다.
- `de_case --target`(특정 기관만 수집)은 테스트용입니다. 그 결과를 적재하면 다른 기관의 수집실패 기록이 해소로 지워집니다.
- 유권해석 PK가 법령해석일련번호 하나뿐이라, 다른 기관에서 같은 번호가 나오면 먼저 수집된 것만 남고 경고 로그가 찍힙니다. 이 경고가 보이면 PK 구성을 다시 확인해야 합니다.
