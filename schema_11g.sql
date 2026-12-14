-- =====================================================================
--  ComplaintHub - Oracle schema for Oracle XE 11g
-- =====================================================================
--  Oracle 11g has no GENERATED ALWAYS AS IDENTITY, so every auto number
--  is made with a SEQUENCE + a BEFORE INSERT TRIGGER. The tables, keys
--  and constraints are the same as in schema.sql. The Python code works
--  with both files (it reads the new id with RETURNING ... INTO).
--
--  Step 0 (run once as SYSTEM, in SQL*Plus):
--      CREATE USER complainthub IDENTIFIED BY ComplaintHub123;
--      GRANT CONNECT, RESOURCE TO complainthub;
--      ALTER USER complainthub QUOTA UNLIMITED ON USERS;
--
--  Step 1 (run as the new user):
--      sqlplus complainthub/ComplaintHub123@localhost:1521/XE @schema_11g.sql
--
--  NOTE: no blank lines inside a CREATE statement (SQL*Plus would stop).
-- =====================================================================

SET DEFINE OFF

-- To start again from zero, uncomment these lines (this DELETES data!):
-- DROP TABLE complaint_logs PURGE;
-- DROP TABLE complaints PURGE;
-- DROP TABLE users PURGE;
-- DROP SEQUENCE seq_users;
-- DROP SEQUENCE seq_complaints;
-- DROP SEQUENCE seq_complaint_logs;

-- ---------------------------------------------------------------------
-- Sequences (the "auto number" generators)
-- ---------------------------------------------------------------------
CREATE SEQUENCE seq_users          START WITH 1 INCREMENT BY 1 NOCACHE;
CREATE SEQUENCE seq_complaints     START WITH 1 INCREMENT BY 1 NOCACHE;
CREATE SEQUENCE seq_complaint_logs START WITH 1 INCREMENT BY 1 NOCACHE;

-- ---------------------------------------------------------------------
-- 1) USERS
-- ---------------------------------------------------------------------
CREATE TABLE users (
    user_id        NUMBER(10)         NOT NULL,
    full_name      VARCHAR2(100)  NOT NULL,
    email          VARCHAR2(150)  NOT NULL,
    password_hash  VARCHAR2(300)  NOT NULL,
    user_role      VARCHAR2(10)   DEFAULT 'USER' NOT NULL,
    created_at     TIMESTAMP      DEFAULT SYSTIMESTAMP NOT NULL,
    CONSTRAINT pk_users       PRIMARY KEY (user_id),
    CONSTRAINT uq_users_email UNIQUE (email),
    CONSTRAINT ck_users_role  CHECK (user_role IN ('USER', 'STAFF', 'ADMIN'))
);

-- ---------------------------------------------------------------------
-- 2) COMPLAINTS
-- ---------------------------------------------------------------------
CREATE TABLE complaints (
    complaint_id       NUMBER(10)         NOT NULL,
    tracking_code      VARCHAR2(12)   NOT NULL,
    user_id            NUMBER(10)         NOT NULL,
    title              VARCHAR2(150)  NOT NULL,
    category           VARCHAR2(20)   DEFAULT 'GENERAL'   NOT NULL,
    priority           VARCHAR2(10)   DEFAULT 'MEDIUM'    NOT NULL,
    description        CLOB           NOT NULL,
    status             VARCHAR2(15)   DEFAULT 'SUBMITTED' NOT NULL,
    assigned_staff_id  NUMBER(10),
    resolution_note    CLOB,
    created_at         TIMESTAMP      DEFAULT SYSTIMESTAMP NOT NULL,
    updated_at         TIMESTAMP      DEFAULT SYSTIMESTAMP NOT NULL,
    CONSTRAINT pk_complaints          PRIMARY KEY (complaint_id),
    CONSTRAINT uq_complaints_tracking UNIQUE (tracking_code),
    CONSTRAINT fk_complaints_user     FOREIGN KEY (user_id)
                                      REFERENCES users (user_id),
    CONSTRAINT fk_complaints_staff    FOREIGN KEY (assigned_staff_id)
                                      REFERENCES users (user_id) ON DELETE SET NULL,
    CONSTRAINT ck_complaints_code     CHECK (REGEXP_LIKE(tracking_code, '^CMP-[A-Z0-9]{8}$')),
    CONSTRAINT ck_complaints_category CHECK (category IN
        ('GENERAL', 'TECHNICAL', 'BILLING', 'SERVICE', 'FACILITIES', 'OTHER')),
    CONSTRAINT ck_complaints_priority CHECK (priority IN
        ('LOW', 'MEDIUM', 'HIGH', 'URGENT')),
    CONSTRAINT ck_complaints_status   CHECK (status IN
        ('SUBMITTED', 'IN_PROGRESS', 'RESOLVED', 'CLOSED'))
);

-- ---------------------------------------------------------------------
-- 3) COMPLAINT_LOGS  (history / audit trail of every complaint)
-- ---------------------------------------------------------------------
CREATE TABLE complaint_logs (
    log_id        NUMBER(10)         NOT NULL,
    complaint_id  NUMBER(10)         NOT NULL,
    changed_by    NUMBER(10)         NOT NULL,
    action        VARCHAR2(20)   NOT NULL,
    old_status    VARCHAR2(15),
    new_status    VARCHAR2(15),
    remarks       CLOB,
    created_at    TIMESTAMP      DEFAULT SYSTIMESTAMP NOT NULL,
    CONSTRAINT pk_complaint_logs  PRIMARY KEY (log_id),
    CONSTRAINT fk_logs_complaint  FOREIGN KEY (complaint_id)
                                  REFERENCES complaints (complaint_id) ON DELETE CASCADE,
    CONSTRAINT fk_logs_user       FOREIGN KEY (changed_by)
                                  REFERENCES users (user_id),
    CONSTRAINT ck_logs_action     CHECK (action IN
        ('CREATED', 'STATUS_CHANGE', 'ASSIGNED', 'NOTE')),
    CONSTRAINT ck_logs_old_status CHECK (old_status IS NULL OR old_status IN
        ('SUBMITTED', 'IN_PROGRESS', 'RESOLVED', 'CLOSED')),
    CONSTRAINT ck_logs_new_status CHECK (new_status IS NULL OR new_status IN
        ('SUBMITTED', 'IN_PROGRESS', 'RESOLVED', 'CLOSED'))
);

-- ---------------------------------------------------------------------
-- Triggers: fill the primary key from the sequence when it is empty
-- ---------------------------------------------------------------------
CREATE OR REPLACE TRIGGER trg_users_bi
BEFORE INSERT ON users
FOR EACH ROW
BEGIN
    IF :NEW.user_id IS NULL THEN
        SELECT seq_users.NEXTVAL INTO :NEW.user_id FROM dual;
    END IF;
END;
/

CREATE OR REPLACE TRIGGER trg_complaints_bi
BEFORE INSERT ON complaints
FOR EACH ROW
BEGIN
    IF :NEW.complaint_id IS NULL THEN
        SELECT seq_complaints.NEXTVAL INTO :NEW.complaint_id FROM dual;
    END IF;
END;
/

CREATE OR REPLACE TRIGGER trg_complaint_logs_bi
BEFORE INSERT ON complaint_logs
FOR EACH ROW
BEGIN
    IF :NEW.log_id IS NULL THEN
        SELECT seq_complaint_logs.NEXTVAL INTO :NEW.log_id FROM dual;
    END IF;
END;
/

-- ---------------------------------------------------------------------
-- Indexes on foreign keys / filter columns (faster dashboards)
-- ---------------------------------------------------------------------
CREATE INDEX idx_complaints_user   ON complaints (user_id);
CREATE INDEX idx_complaints_staff  ON complaints (assigned_staff_id);
CREATE INDEX idx_complaints_status ON complaints (status);
CREATE INDEX idx_logs_complaint    ON complaint_logs (complaint_id);

COMMIT;

-- Quick checks:
-- SELECT table_name FROM user_tables ORDER BY table_name;      -- 3 tables
-- SELECT trigger_name, status FROM user_triggers;              -- 3 ENABLED
