-- CreatorScout SQLite Schema
-- Designed for clean migration to PostgreSQL (explicit foreign keys, indexes, ISO timestamps).

PRAGMA foreign_keys = ON;

-- 1. campaigns
CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    target_country TEXT NOT NULL,
    target_language TEXT NOT NULL,
    target_genres_json TEXT NOT NULL DEFAULT '[]',
    description TEXT DEFAULT '',
    budget_amount REAL,
    currency TEXT DEFAULT 'USD',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 2. scoring_configurations (versioned so older scores remain reproducible)
CREATE TABLE IF NOT EXISTS scoring_configurations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_name TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    weights_json TEXT NOT NULL,
    high_threshold REAL NOT NULL DEFAULT 80.0,
    medium_threshold REAL NOT NULL DEFAULT 60.0,
    min_evidence_coverage REAL NOT NULL DEFAULT 70.0,
    notes TEXT DEFAULT '',
    created_by TEXT DEFAULT 'System',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scoring_configs_active ON scoring_configurations(is_active);

-- 3. authors
CREATE TABLE IF NOT EXISTS authors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    country TEXT DEFAULT 'Unknown',
    language TEXT DEFAULT 'Unknown',
    genre TEXT DEFAULT 'Unknown',
    secondary_genres_json TEXT DEFAULT '[]',
    author_type TEXT DEFAULT 'Unknown',
    bio TEXT DEFAULT '',
    published_works_json TEXT DEFAULT '[]',
    serial_works_count INTEGER,
    publishing_activity TEXT DEFAULT 'Unknown',
    reader_engagement_signals TEXT DEFAULT '',
    community_presence TEXT DEFAULT '',
    portfolio_url TEXT DEFAULT '',
    normalized_portfolio_url TEXT DEFAULT '',
    website_url TEXT DEFAULT '',
    normalized_website_domain TEXT DEFAULT '',
    contact_url TEXT DEFAULT '',
    community_profile_url TEXT DEFAULT '',
    profile_identifier TEXT DEFAULT '',
    platform_name TEXT DEFAULT '',
    public_contact_route TEXT DEFAULT '',
    potential_duplicate_flag INTEGER NOT NULL DEFAULT 0,
    duplicate_review_note TEXT DEFAULT '',
    discovery_channel TEXT DEFAULT 'Manual Entry',
    acquisition_source TEXT DEFAULT '',
    referral_info TEXT DEFAULT '',
    owner TEXT DEFAULT 'Unassigned',
    campaign_id INTEGER,
    stage TEXT NOT NULL DEFAULT 'Discovered',
    rejection_reason TEXT DEFAULT '',
    follow_up_date TEXT DEFAULT '',
    last_interaction_at TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    acquisition_cost REAL,
    is_sample INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_authors_normalized_name ON authors(normalized_name);
CREATE INDEX IF NOT EXISTS idx_authors_portfolio ON authors(normalized_portfolio_url);
CREATE INDEX IF NOT EXISTS idx_authors_domain ON authors(normalized_website_domain);
CREATE INDEX IF NOT EXISTS idx_authors_profile_id ON authors(profile_identifier);
CREATE INDEX IF NOT EXISTS idx_authors_platform ON authors(platform_name);
CREATE INDEX IF NOT EXISTS idx_authors_stage ON authors(stage);
CREATE INDEX IF NOT EXISTS idx_authors_country ON authors(country);
CREATE INDEX IF NOT EXISTS idx_authors_language ON authors(language);
CREATE INDEX IF NOT EXISTS idx_authors_genre ON authors(genre);

-- Author-level unique constraints (NEVER unique on website domain, platform, or shared directory URL alone)
CREATE UNIQUE INDEX IF NOT EXISTS uq_authors_platform_profile
    ON authors(LOWER(platform_name), LOWER(profile_identifier))
    WHERE platform_name != '' AND profile_identifier != '';

CREATE UNIQUE INDEX IF NOT EXISTS uq_authors_portfolio_name
    ON authors(normalized_portfolio_url, normalized_name)
    WHERE normalized_portfolio_url != '';

-- 4. author_sources
CREATE TABLE IF NOT EXISTS author_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL,
    source_url TEXT NOT NULL,
    normalized_source_url TEXT DEFAULT '',
    website_domain TEXT DEFAULT '',
    platform_name TEXT DEFAULT '',
    source_type TEXT DEFAULT 'portfolio',
    title TEXT DEFAULT '',
    fetch_status TEXT DEFAULT 'not_attempted',
    extracted_excerpt TEXT DEFAULT '',
    fetched_at TEXT NOT NULL,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_author_sources_author ON author_sources(author_id);

-- 5. author_evidence (separates verified facts from AI hypotheses and unknown info)
CREATE TABLE IF NOT EXISTS author_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL,
    evidence_type TEXT NOT NULL, -- 'verified_fact' | 'ai_hypothesis' | 'missing_info'
    criterion_key TEXT DEFAULT '',
    claim_text TEXT NOT NULL,
    source_url TEXT DEFAULT '',
    confidence TEXT DEFAULT 'medium', -- 'high' | 'medium' | 'low' | 'unknown'
    created_at TEXT NOT NULL,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_author_evidence_author ON author_evidence(author_id);
CREATE INDEX IF NOT EXISTS idx_author_evidence_type ON author_evidence(evidence_type);

-- 6. author_scores (versioned history preserved)
CREATE TABLE IF NOT EXISTS author_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL,
    config_id INTEGER,
    config_version TEXT NOT NULL DEFAULT 'v1',
    weights_json TEXT NOT NULL,
    criterion_scores_json TEXT NOT NULL, -- {key: score or null}
    criterion_reasons_json TEXT NOT NULL DEFAULT '{}',
    criterion_sources_json TEXT NOT NULL DEFAULT '{}',
    missing_info_json TEXT NOT NULL DEFAULT '[]',
    final_score REAL,
    evidence_coverage REAL NOT NULL DEFAULT 0.0,
    is_provisional INTEGER NOT NULL DEFAULT 0,
    ranking_eligible INTEGER NOT NULL DEFAULT 0,
    confidence_assessment TEXT DEFAULT 'Unknown',
    priority_category TEXT NOT NULL DEFAULT 'Pending Review',
    override_score REAL,
    override_priority TEXT DEFAULT '',
    override_reason TEXT DEFAULT '',
    overridden_by TEXT DEFAULT '',
    marked_unsuitable INTEGER NOT NULL DEFAULT 0,
    recommended_next_action TEXT DEFAULT '',
    model_used TEXT DEFAULT 'python-rubric',
    is_latest INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE,
    FOREIGN KEY (config_id) REFERENCES scoring_configurations(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_author_scores_author ON author_scores(author_id);
CREATE INDEX IF NOT EXISTS idx_author_scores_latest ON author_scores(author_id, is_latest);

-- 7. outreach_drafts
CREATE TABLE IF NOT EXISTS outreach_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL,
    channel TEXT NOT NULL, -- cold_email | linkedin_connection_request | linkedin_inmail | social_dm | follow_up_1 | follow_up_2
    language TEXT NOT NULL DEFAULT 'English',
    subject TEXT DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    facts_used_json TEXT NOT NULL DEFAULT '[]',
    personalization_note TEXT DEFAULT '',
    insufficient_evidence INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'Draft', -- 'Draft' | 'Approved' | 'Sent'
    is_approved INTEGER NOT NULL DEFAULT 0,
    is_sent INTEGER NOT NULL DEFAULT 0,
    approved_by TEXT DEFAULT '',
    approved_at TEXT DEFAULT '',
    sent_at TEXT DEFAULT '',
    model_used TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_outreach_drafts_author ON outreach_drafts(author_id);
CREATE INDEX IF NOT EXISTS idx_outreach_drafts_status ON outreach_drafts(status);

-- 8. communication_events
CREATE TABLE IF NOT EXISTS communication_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL,
    channel TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'outbound', -- 'outbound' | 'inbound'
    summary TEXT NOT NULL,
    details TEXT DEFAULT '',
    actor TEXT DEFAULT 'Growth Team',
    event_at TEXT NOT NULL,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_comm_events_author ON communication_events(author_id);

-- 9. crm_stage_history (real event timestamps for funnel & stage velocity analytics)
CREATE TABLE IF NOT EXISTS crm_stage_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL,
    from_stage TEXT DEFAULT '',
    to_stage TEXT NOT NULL,
    reason TEXT DEFAULT '',
    actor TEXT DEFAULT 'Growth Team',
    changed_at TEXT NOT NULL,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_stage_history_author ON crm_stage_history(author_id);
CREATE INDEX IF NOT EXISTS idx_stage_history_to_stage ON crm_stage_history(to_stage);

-- 10. follow_up_tasks
CREATE TABLE IF NOT EXISTS follow_up_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL,
    task_title TEXT NOT NULL,
    due_date TEXT DEFAULT '',
    assigned_to TEXT DEFAULT 'Unassigned',
    status TEXT NOT NULL DEFAULT 'Open', -- 'Open' | 'Done' | 'Skipped'
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    completed_at TEXT DEFAULT '',
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_follow_up_author ON follow_up_tasks(author_id);

-- 11. automation_rules
CREATE TABLE IF NOT EXISTS automation_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    trigger_condition TEXT NOT NULL,
    delay_hours INTEGER NOT NULL DEFAULT 48,
    reminder_type TEXT NOT NULL DEFAULT 'In-App Reminder',
    reminder_message TEXT NOT NULL,
    responsible_member TEXT DEFAULT 'Onboarding Lead',
    escalation_condition TEXT DEFAULT '',
    is_enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 12. automation_execution_logs
CREATE TABLE IF NOT EXISTS automation_execution_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER,
    author_id INTEGER,
    rule_name TEXT NOT NULL,
    trigger_condition TEXT NOT NULL,
    execution_mode TEXT NOT NULL DEFAULT 'Simulated',
    status TEXT NOT NULL DEFAULT 'Executed', -- 'Executed' | 'Escalated' | 'Skipped'
    message_preview TEXT DEFAULT '',
    executed_at TEXT NOT NULL,
    FOREIGN KEY (rule_id) REFERENCES automation_rules(id) ON DELETE SET NULL,
    FOREIGN KEY (author_id) REFERENCES authors(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_auto_logs_executed_at ON automation_execution_logs(executed_at);

-- 13. community_messages
CREATE TABLE IF NOT EXISTS community_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_platform TEXT NOT NULL DEFAULT 'Discord (Import)',
    sender_handle TEXT NOT NULL,
    channel_name TEXT DEFAULT '#new-authors',
    message_text TEXT NOT NULL,
    category TEXT DEFAULT 'Unclassified',
    suggested_response TEXT DEFAULT '',
    source_docs_json TEXT DEFAULT '[]',
    confidence TEXT DEFAULT 'low',
    needs_escalation INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'New', -- 'New' | 'Drafted' | 'Approved' | 'Resolved' | 'Escalated'
    approved_response TEXT DEFAULT '',
    is_sample INTEGER NOT NULL DEFAULT 0,
    received_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_community_status ON community_messages(status);

-- 14. activity_logs
CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL, -- 'author' | 'scoring' | 'outreach' | 'automation' | 'community' | 'system'
    entity_id INTEGER,
    action TEXT NOT NULL,
    details TEXT DEFAULT '',
    actor TEXT DEFAULT 'Growth Team',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_entity ON activity_logs(entity_type, entity_id);
