-- Simulated CloudPulse B2B SaaS Billing PostgreSQL schema & seed data
-- Intentionally omits physical FK constraints & includes undocumented status 'FROZEN_LEGAL'
-- to demonstrate implicit FK discovery, cross-source conflict detection, and PII column governance.

DROP TABLE IF EXISTS t_inv_ledger;
DROP TABLE IF EXISTS t_sub_contract;
DROP TABLE IF EXISTS t_ent_account;

CREATE TABLE t_ent_account (
    id SERIAL PRIMARY KEY,
    account_code VARCHAR(32) NOT NULL UNIQUE,
    company_name VARCHAR(128) NOT NULL,
    tier VARCHAR(16) NOT NULL,
    owner_email VARCHAR(128) NOT NULL,
    is_deleted SMALLINT NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE t_sub_contract (
    id SERIAL PRIMARY KEY,
    account_id INT NOT NULL,
    plan_code VARCHAR(32) NOT NULL,
    mrr_cents INT NOT NULL,
    status VARCHAR(32) NOT NULL,
    is_deleted SMALLINT NOT NULL DEFAULT 0,
    updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE t_inv_ledger (
    id SERIAL PRIMARY KEY,
    contract_id INT NOT NULL,
    amount_cents INT NOT NULL,
    invoice_status VARCHAR(16) NOT NULL,
    issued_at TIMESTAMP NOT NULL DEFAULT NOW()
);

INSERT INTO t_ent_account (account_code, company_name, tier, owner_email, is_deleted) VALUES
('ACC-1001', 'Apex Robotics Ltd',     'VIP', 'cfo@apexrobotics.example.com', 0),
('ACC-1002', 'Northstar Logistics',   'ENT', 'ops@northstar.example.com',    0),
('ACC-1003', 'BrightLeaf Retail',     'SMB', 'admin@brightleaf.example.com', 0),
('ACC-1004', 'Meridian FinTech',      'VIP', 'legal@meridian.example.com',   0),
('ACC-9999', 'Archived Test Corp',    'SMB', 'test@deleted.example.com',     1);

INSERT INTO t_sub_contract (account_id, plan_code, mrr_cents, status, is_deleted) VALUES
(1, 'ENTERPRISE_AI', 1200000, 'ACTIVE',       0),
(2, 'PRO_PLATFORM',   450000, 'ACTIVE',       0),
(3, 'STARTER',         80000, 'PAST_DUE',     0),
(4, 'ENTERPRISE_AI', 1500000, 'FROZEN_LEGAL', 0),
(2, 'ADDON_AUDIT',    120000, 'TRIAL',        0),
(3, 'STARTER',         80000, 'CHURNED',      0),
(5, 'STARTER',         50000, 'ACTIVE',       1);

INSERT INTO t_inv_ledger (contract_id, amount_cents, invoice_status) VALUES
(1, 1200000, 'PAID'),
(2,  450000, 'PAID'),
(3,   80000, 'OPEN'),
(4, 1500000, 'VOID');
