-- TB_결정내역 (테이블정의서 기준. 2026-11-26 DBA 변경: PK 외 데이터 컬럼 NULL 허용)
CREATE TABLE tb_dcsn_dts (
    dcsnst_id     varchar(20)   NOT NULL,
    param_id      varchar(20)   NULL,
    dcsnst_seq    int4          NULL,
    inst_nm       varchar(256)  NULL,
    item_no       varchar(20)   NULL,
    item_nm       varchar(256)  NULL,
    dcsn_ymd      varchar(10)   NULL,
    dcsn_ctxt     text          NULL,
    inpt_pgm_id   varchar(20)   NOT NULL,
    inpt_dt       timestamp     NOT NULL DEFAULT now(),
    chg_pgm_id    varchar(20)   NOT NULL,
    chg_dt        timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_tb_dcsn_dts PRIMARY KEY (dcsnst_id)
);

COMMENT ON TABLE  tb_dcsn_dts             IS 'TB_결정내역';
COMMENT ON COLUMN tb_dcsn_dts.dcsnst_id   IS '결정문아이디 (target + 결정문일련번호, 예: ppc9759)';
COMMENT ON COLUMN tb_dcsn_dts.param_id    IS '파라미터아이디 (목록조회 API target)';
COMMENT ON COLUMN tb_dcsn_dts.dcsnst_seq  IS '결정문일련번호';
COMMENT ON COLUMN tb_dcsn_dts.inst_nm     IS '기관명';
COMMENT ON COLUMN tb_dcsn_dts.item_no     IS '항목번호 (사건번호, 안건번호)';
COMMENT ON COLUMN tb_dcsn_dts.item_nm     IS '항목명 (사건명, 안건명)';
COMMENT ON COLUMN tb_dcsn_dts.dcsn_ymd    IS '결정일자 (결정일자, 의결일자 / YYYYMMDD)';
COMMENT ON COLUMN tb_dcsn_dts.dcsn_ctxt   IS '결정본문내용 (주문 + 이유)';
COMMENT ON COLUMN tb_dcsn_dts.inpt_pgm_id IS '입력프로그램아이디';
COMMENT ON COLUMN tb_dcsn_dts.inpt_dt     IS '입력일시';
COMMENT ON COLUMN tb_dcsn_dts.chg_pgm_id  IS '변경프로그램아이디';
COMMENT ON COLUMN tb_dcsn_dts.chg_dt      IS '변경일시 (값이 바뀐 경우에만 갱신)';
