-- Schema for the theater crawler (MySQL 8.x).
-- Based on the course initialization script, with these approved changes:
--   * start_at, end_at, last_seen_at are DATETIME (local Bucharest time, no TZ conversion).
--   * shows.source_url_hash = SHA-256 of the normalized source URL, UNIQUE
--     (source_url itself is too long for a unique index).
--   * performances.venue is NOT NULL DEFAULT '' and (show_id, start_at, venue) is UNIQUE
--     (a NULL venue would break uniqueness).
--   * shows.is_current: current repertoire vs archive, as published on /repertoriu/.
-- The database itself is created by `python -m theater.setup_db`, which applies this file
-- to both DB_NAME and DB_TEST_NAME. No CREATE DATABASE / USE here on purpose.

CREATE TABLE IF NOT EXISTS shows (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,

    title VARCHAR(255) NOT NULL,
    author VARCHAR(255) NULL,
    director VARCHAR(255) NULL,
    description TEXT NULL,
    genre VARCHAR(255) NULL,
    language VARCHAR(255) NULL,

    duration_minutes INT UNSIGNED NULL,
    duration_text VARCHAR(255) NULL,
    age_recommendation VARCHAR(255) NULL,
    premiere_date DATE NULL,
    -- TRUE if listed under "REPERTORIU CURENT" on /repertoriu/, FALSE if under "ARHIVA".
    is_current BOOLEAN NOT NULL DEFAULT FALSE,

    cast_json JSON NULL,
    team_json JSON NULL,

    poster_storage ENUM('file', 'base64') NULL,
    poster_path VARCHAR(1024) NULL,
    poster_base64 LONGTEXT NULL,
    poster_mime_type VARCHAR(100) NULL,
    poster_source_url VARCHAR(2048) NULL,
    poster_hash CHAR(64) NULL,

    source_url VARCHAR(2048) NOT NULL,
    source_url_hash CHAR(64) NOT NULL,
    last_seen_at DATETIME NULL,

    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    UNIQUE KEY uq_shows_source_url_hash (source_url_hash),
    INDEX idx_shows_title (title),
    INDEX idx_shows_author (author),
    INDEX idx_shows_director (director),
    INDEX idx_shows_premiere_date (premiere_date),
    INDEX idx_shows_is_current (is_current)
)
ENGINE = InnoDB
DEFAULT CHARACTER SET = utf8mb4
COLLATE = utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS performances (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    show_id BIGINT UNSIGNED NOT NULL,

    start_at DATETIME NOT NULL,
    end_at DATETIME NULL,
    venue VARCHAR(255) NOT NULL DEFAULT '',
    performance_type VARCHAR(100) NULL,
    status VARCHAR(50) NULL,
    notes TEXT NULL,

    source_url VARCHAR(2048) NULL,
    last_seen_at DATETIME NULL,

    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT fk_performances_show
        FOREIGN KEY (show_id)
        REFERENCES shows(id)
        ON DELETE CASCADE
        ON UPDATE CASCADE,

    UNIQUE KEY uq_performances_show_start_venue (show_id, start_at, venue),
    INDEX idx_performances_show_id (show_id),
    INDEX idx_performances_start_at (start_at),
    INDEX idx_performances_venue (venue),
    INDEX idx_performances_show_date (show_id, start_at)
)
ENGINE = InnoDB
DEFAULT CHARACTER SET = utf8mb4
COLLATE = utf8mb4_unicode_ci;
