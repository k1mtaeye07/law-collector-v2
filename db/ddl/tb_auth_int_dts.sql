-- TB_유권해석내역 (테이블정의서 기준. 2026-11-26 DBA 변경: PK 외 데이터 컬럼 NULL 허용)
CREATE TABLE tb_auth_int_dts (
    auth_int_seq  int4          NOT NULL,
    agnd_no       varchar(20)   NULL,
    agnd_nm       varchar(256)  NULL,
    auth_int_ymd  varchar(10)   NULL,
    inst_nm       varchar(256)  NULL,
    file_ctxt     text          NULL,
    param_id      varchar(20)   NULL,
    relt_law_nm   text          NULL,
    inpt_pgm_id   varchar(20)   NOT NULL,
    inpt_dt       timestamp     NOT NULL DEFAULT now(),
    chg_pgm_id    varchar(20)   NOT NULL,
    chg_dt        timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_tb_auth_int_dts PRIMARY KEY (auth_int_seq)
);

COMMENT ON TABLE  tb_auth_int_dts              IS 'TB_유권해석내역';
COMMENT ON COLUMN tb_auth_int_dts.auth_int_seq IS '유권해석일련번호 (법령해석일련번호)';
COMMENT ON COLUMN tb_auth_int_dts.agnd_no      IS '안건번호';
COMMENT ON COLUMN tb_auth_int_dts.agnd_nm      IS '안건명';
COMMENT ON COLUMN tb_auth_int_dts.auth_int_ymd IS '유권해석일자 (해석일자, YYYYMMDD)';
COMMENT ON COLUMN tb_auth_int_dts.inst_nm      IS '기관명 (해석기관명)';
COMMENT ON COLUMN tb_auth_int_dts.file_ctxt    IS '파일본문내용 (질의요지 + 회답 + 이유)';
COMMENT ON COLUMN tb_auth_int_dts.param_id     IS '파라미터아이디 (목록조회 API target)';
COMMENT ON COLUMN tb_auth_int_dts.relt_law_nm  IS '관련법령명 (구분자 , 로 통일)';
COMMENT ON COLUMN tb_auth_int_dts.inpt_pgm_id  IS '입력프로그램아이디';
COMMENT ON COLUMN tb_auth_int_dts.inpt_dt      IS '입력일시';
COMMENT ON COLUMN tb_auth_int_dts.chg_pgm_id   IS '변경프로그램아이디';
COMMENT ON COLUMN tb_auth_int_dts.chg_dt       IS '변경일시 (값이 바뀐 경우에만 갱신)';
