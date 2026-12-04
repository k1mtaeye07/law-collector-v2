"""
유권해석·결정례 테이블 정의와 적재 SQL
  내역     : tb_auth_int_dts / tb_dcsn_dts
  수집실패 : tb_auth_int_clct_fail / tb_dcsn_clct_fail (대상 1건당 1행, 법령 tb_law_clct_fail 과 같은 규칙)

- full 전용. 내역은 UPSERT: 신규 INSERT, 기존 행은 값이 바뀐 경우에만 UPDATE (chg_dt·chg_pgm_id 갱신). TRUNCATE 하지 않음
- 수집실패: 이번에 실패하지 않은 건 삭제(해소) → 이번 실패 upsert (최초 실패 = inpt_dt, 최종 실패 = clct_ymd / chg_dt)
- 임시테이블(tmp_*): CSV 를 그대로 받는 세션 전용 테이블 (전 컬럼 text, COMMIT 시 자동 삭제)
- 프로그램ID·수집일자는 실행 시 파라미터 %(pgm_id)s, %(clct_ymd)s 로 전달
"""
from __future__ import annotations

from crawl import auth_int, de_case

COMMON_COLS = ['inpt_pgm_id', 'inpt_dt', 'chg_pgm_id', 'chg_dt']

# 테이블 정의: 임시테이블명, CSV 컬럼, PK, 정수 컬럼, 필수(NOT NULL) 컬럼 (nn_cols: not null columns)
SPECS = {
    auth_int.TABLE: {
        'tmp': 'tmp_auth_int_dts',
        'csv_cols': [c.lower() for c in auth_int.HEADERS],
        'pk': 'auth_int_seq',
        'int_cols': ['auth_int_seq'],
        #'nn_cols': ['auth_int_seq', 'agnd_no', 'agnd_nm', 'auth_int_ymd', 'inst_nm', 'param_id'],
        'nn_cols': ['auth_int_seq'],
    },
    auth_int.FAIL_TABLE: {
        'tmp': 'tmp_auth_int_clct_fail',
        'csv_cols': [c.lower() for c in auth_int.FAIL_HEADERS],
        'pk': 'auth_int_seq',
        'int_cols': ['auth_int_seq'],
        'nn_cols': ['auth_int_seq', 'param_id', 'url_path_nm'],
    },
    de_case.TABLE: {
        'tmp': 'tmp_dcsn_dts',
        'csv_cols': [c.lower() for c in de_case.HEADERS],
        'pk': 'dcsnst_id',
        'int_cols': ['dcsnst_seq'],
        #'nn_cols': ['dcsnst_id', 'param_id', 'dcsnst_seq', 'inst_nm'],
        'nn_cols': ['dcsnst_id'],
    },
    de_case.FAIL_TABLE: {
        'tmp': 'tmp_dcsn_clct_fail',
        'csv_cols': [c.lower() for c in de_case.FAIL_HEADERS],
        'pk': 'dcsnst_id',
        'int_cols': ['dcsnst_seq'],
        'nn_cols': ['dcsnst_id', 'param_id', 'dcsnst_seq', 'url_path_nm'],
    },
}

# main.py --job 이름 → (내역 테이블, 수집실패 테이블)
JOBS = {
    'auth_int': (auth_int.TABLE, auth_int.FAIL_TABLE),
    'de_case':  (de_case.TABLE, de_case.FAIL_TABLE),
}


def expected_columns() -> dict:
    """precheck 용: 테이블별 필수 컬럼"""
    exp = {}
    for table, fail_table in JOBS.values():
        exp[table] = SPECS[table]['csv_cols'] + COMMON_COLS
        exp[fail_table] = ['clct_ymd'] + SPECS[fail_table]['csv_cols'] + COMMON_COLS
    return exp


def _cast(col: str, int_cols: list) -> str:
    if col in int_cols:   # 숫자가 아니면 NULL (필수 정수 컬럼은 delete_invalid_sql 에서 미리 걸러짐)
        return f"CASE WHEN s.{col} ~ '^[0-9]+$' THEN s.{col}::int4 END"
    return f"NULLIF(s.{col}, '')"


# ── CSV → 임시테이블 ────────────────────────────────────────────────────────
def create_tmp_sql(table: str) -> str:
    t = SPECS[table]
    cols = ', '.join(f'{c} text' for c in t['csv_cols'])
    return f"CREATE TEMP TABLE {t['tmp']} ({cols}) ON COMMIT DROP"


def copy_sql(table: str) -> str:
    t = SPECS[table]
    return f"COPY {t['tmp']} ({', '.join(t['csv_cols'])}) FROM STDIN WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')"


def delete_invalid_sql(table: str) -> str:
    """키/필수값이 비었거나 필수 정수 컬럼이 숫자가 아닌 행 제거 (1건 때문에 전체 롤백되는 것 방지)"""
    t = SPECS[table]
    conds = []
    for c in t['nn_cols']:
        if c in t['int_cols']:
            conds.append(f"COALESCE({c}, '') !~ '^[0-9]+$'")
        else:
            conds.append(f"COALESCE({c}, '') = ''")
    return f"DELETE FROM {t['tmp']} WHERE {' OR '.join(conds)}"


# ── 내역: UPSERT ───────────────────────────────────────────────────────────
def count_new_sql(table: str) -> str:
    t = SPECS[table]
    pk = t['pk']
    return (f"SELECT count(*) FROM {t['tmp']} s "
            f"WHERE NOT EXISTS (SELECT 1 FROM {table} b WHERE b.{pk} = {_cast(pk, t['int_cols'])})")


def upsert_sql(table: str) -> str:
    t = SPECS[table]
    cols = t['csv_cols']
    non_pk = [c for c in cols if c != t['pk']]
    exprs = ', '.join(_cast(c, t['int_cols']) for c in cols)
    set_clause = ',\n    '.join(f'{c} = EXCLUDED.{c}' for c in non_pk)
    old_row = ', '.join(f'{table}.{c}' for c in non_pk)
    new_row = ', '.join(f'EXCLUDED.{c}' for c in non_pk)
    return f"""
INSERT INTO {table} ({', '.join(cols)}, inpt_pgm_id, chg_pgm_id)
SELECT {exprs}, %(pgm_id)s, %(pgm_id)s
FROM {t['tmp']} s
ON CONFLICT ({t['pk']}) DO UPDATE SET
    {set_clause},
    chg_pgm_id = EXCLUDED.chg_pgm_id,
    chg_dt     = now()
WHERE ({old_row}) IS DISTINCT FROM ({new_row})
"""


# ── 수집실패 ────────────────────────────────────────────────────────────────
def resolve_fail_sql(fail_table: str) -> str:
    """해소(삭제): 이번에 실패하지 않은 건 전부 = 성공했거나 API 목록에서 없어진 건
    (목록 조회가 하나라도 실패하면 CSV 가 만들어지지 않아 적재되지 않으므로, 적재 시점의 목록은 완전함)"""
    t = SPECS[fail_table]
    pk = t['pk']
    return (f"DELETE FROM {fail_table} f "
            f"WHERE NOT EXISTS (SELECT 1 FROM {t['tmp']} s WHERE s.{pk} = f.{pk}::text)")


def count_new_fail_sql(fail_table: str) -> str:
    t = SPECS[fail_table]
    pk = t['pk']
    return (f"SELECT count(DISTINCT s.{pk}) FROM {t['tmp']} s "
            f"WHERE NOT EXISTS (SELECT 1 FROM {fail_table} f WHERE f.{pk}::text = s.{pk})")


def upsert_fail_sql(fail_table: str) -> str:
    """신규 실패 insert / 기존 실패는 최종실패일자·오류만 갱신 (inpt_dt = 최초 실패 일시 유지)"""
    t = SPECS[fail_table]
    cols = t['csv_cols']
    non_pk = [c for c in cols if c != t['pk']]
    set_clause = ',\n    '.join(f'{c} = EXCLUDED.{c}' for c in ['clct_ymd'] + non_pk)
    return f"""
INSERT INTO {fail_table} (clct_ymd, {', '.join(cols)}, inpt_pgm_id, chg_pgm_id)
SELECT DISTINCT ON (s.{t['pk']}) %(clct_ymd)s, {', '.join(_cast(c, t['int_cols']) for c in cols)}, %(pgm_id)s, %(pgm_id)s
FROM {t['tmp']} s
ORDER BY s.{t['pk']}
ON CONFLICT ({t['pk']}) DO UPDATE SET
    {set_clause},
    chg_pgm_id = EXCLUDED.chg_pgm_id,
    chg_dt     = now()
"""


def count_sql(table: str) -> str:
    return f"SELECT count(*) FROM {table}"
