-- Phase 1 schema extensions. Tables are created by SQLAlchemy on startup;
-- this file only prepares the database for later phases (knowledge base).
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
