-- TB_결정례수집실패 : 본문 수집(de_case)에 실패한 결정례 (dcsnst_id 당 1행, full 전용)
--   다음 수집에서 성공하면 삭제, 계속 실패하면 최종실패일자(clct_ymd)·오류만 갱신
--   최초 실패 = inpt_dt / 최종 실패 = clct_ymd, chg_dt
--   적재 시 이번에 실패하지 않은 건 전부 삭제 (성공 또는 API 목록에서 없어짐)
CREATE TABLE tb_dcsn_clct_fail (
    dcsnst_id     varchar(20)   NOT NULL,
    clct_ymd      varchar(10)   NOT NULL,
    param_id      varchar(20)   NOT NULL,
    dcsnst_seq    int4          NOT NULL,
    url_path_nm   varchar       NOT NULL,
    err_nm        varchar(100)  NULL,
    err_ctxt      text          NULL,
    inpt_pgm_id   varchar(20)   NOT NULL,
    inpt_dt       timestamp     NOT NULL DEFAULT now(),
    chg_pgm_id    varchar(20)   NOT NULL,
    chg_dt        timestamp     NOT NULL DEFAULT now(),
    CONSTRAINT pk_tb_dcsn_clct_fail PRIMARY KEY (dcsnst_id)
);

COMMENT ON TABLE  tb_dcsn_clct_fail             IS 'TB_결정례수집실패';
COMMENT ON COLUMN tb_dcsn_clct_fail.dcsnst_id   IS '결정문아이디 (target + 상세링크 ID)';
COMMENT ON COLUMN tb_dcsn_clct_fail.clct_ymd    IS '최종실패수집일자 (실행일, CSV 날짜폴더)';
COMMENT ON COLUMN tb_dcsn_clct_fail.param_id    IS '파라미터아이디 (목록조회 API target)';
COMMENT ON COLUMN tb_dcsn_clct_fail.dcsnst_seq  IS '결정문일련번호 (상세링크 ID)';
COMMENT ON COLUMN tb_dcsn_clct_fail.url_path_nm IS 'URL경로명 (본문 호출 URL)';
COMMENT ON COLUMN tb_dcsn_clct_fail.err_nm      IS '오류명 (최종 실패 시 예외 종류)';
COMMENT ON COLUMN tb_dcsn_clct_fail.err_ctxt    IS '오류내용 (최종 실패 시)';
COMMENT ON COLUMN tb_dcsn_clct_fail.inpt_pgm_id IS '입력프로그램아이디';
COMMENT ON COLUMN tb_dcsn_clct_fail.inpt_dt     IS '입력일시 (최초 실패)';
COMMENT ON COLUMN tb_dcsn_clct_fail.chg_pgm_id  IS '변경프로그램아이디';
COMMENT ON COLUMN tb_dcsn_clct_fail.chg_dt      IS '변경일시 (최종 실패)';
