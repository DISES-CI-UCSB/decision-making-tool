--
-- PostgreSQL database dump
--


-- Dumped from database version 18.4
-- Dumped by pg_dump version 18.4

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: detailed_species_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.detailed_species_jobs (
    job_id text NOT NULL,
    work_key text NOT NULL,
    status text NOT NULL,
    payload_json text NOT NULL,
    result_json text,
    error_code text,
    created_at double precision NOT NULL,
    started_at double precision,
    completed_at double precision,
    compute_ms double precision,
    cancel_requested integer DEFAULT 0 NOT NULL,
    CONSTRAINT detailed_species_jobs_status_check CHECK ((status = ANY (ARRAY['queued'::text, 'running'::text, 'complete'::text, 'failed'::text, 'cancelled'::text])))
);


--
-- Name: manifest_style_requests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.manifest_style_requests (
    id character varying(128) NOT NULL,
    editor_name character varying(255) NOT NULL,
    source_manifest_url text NOT NULL,
    base_manifest_version character varying(128),
    base_manifest_generated_at character varying(128),
    diff_summary jsonb DEFAULT '{}'::jsonb NOT NULL,
    style_changes jsonb DEFAULT '{}'::jsonb NOT NULL,
    status character varying(32) DEFAULT 'pending'::character varying NOT NULL,
    created_by_uid character varying(128) NOT NULL,
    created_by_email character varying(320) NOT NULL,
    created_by_display_name character varying(255),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT manifest_style_requests_status_check CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'published'::character varying, 'rejected'::character varying])::text[])))
);


--
-- Name: saved_solution_scenarios; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.saved_solution_scenarios (
    uid character varying(128) NOT NULL,
    id character varying(128) NOT NULL,
    solution_id character varying(128) NOT NULL,
    label character varying(80) NOT NULL,
    solution_name character varying(255) NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT saved_solution_scenarios_label_check CHECK (((char_length((label)::text) >= 1) AND (char_length((label)::text) <= 80)))
);


--
-- Name: schema_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.schema_migrations (
    version text NOT NULL,
    applied_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: sirap_access_requests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sirap_access_requests (
    uid character varying(128) NOT NULL,
    sirap_id character varying(64) NOT NULL,
    email character varying(320) NOT NULL,
    display_name character varying(255) NOT NULL,
    status character varying(16) NOT NULL,
    reason text,
    requested_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    decided_at timestamp with time zone,
    decided_by character varying(128),
    CONSTRAINT sirap_access_requests_sirap_id_check CHECK (((sirap_id)::text = ANY ((ARRAY['orinoquia'::character varying, 'eje-cafetero'::character varying])::text[]))),
    CONSTRAINT sirap_access_requests_status_check CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'approved'::character varying, 'denied'::character varying])::text[]))),
    CONSTRAINT sirap_no_self_approval CHECK ((NOT (((status)::text = 'approved'::text) AND ((decided_by)::text = (uid)::text))))
);


--
-- Name: totp_used_steps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.totp_used_steps (
    uid character varying(128) NOT NULL,
    factor_id character varying(64) NOT NULL,
    time_step bigint NOT NULL,
    used_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: user_mfa_factors; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_mfa_factors (
    id character varying(64) NOT NULL,
    uid character varying(128) NOT NULL,
    factor_type character varying(32) DEFAULT 'totp'::character varying NOT NULL,
    display_name character varying(128) DEFAULT 'Authenticator app'::character varying NOT NULL,
    secret_ciphertext text NOT NULL,
    algorithm character varying(16) DEFAULT 'SHA1'::character varying NOT NULL,
    digits smallint DEFAULT 6 NOT NULL,
    period_seconds smallint DEFAULT 30 NOT NULL,
    status character varying(16) DEFAULT 'pending'::character varying NOT NULL,
    enrollment_expires_at timestamp with time zone NOT NULL,
    verified_at timestamp with time zone,
    revoked_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT user_mfa_factors_digits_check CHECK ((digits = 6)),
    CONSTRAINT user_mfa_factors_factor_type_check CHECK (((factor_type)::text = 'totp'::text)),
    CONSTRAINT user_mfa_factors_period_seconds_check CHECK ((period_seconds = 30)),
    CONSTRAINT user_mfa_factors_status_check CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'active'::character varying, 'revoked'::character varying])::text[])))
);


--
-- Name: user_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_sessions (
    session_id character varying(64) NOT NULL,
    uid character varying(128) NOT NULL,
    refresh_token_hash character varying(64) NOT NULL,
    totp_verified boolean DEFAULT false NOT NULL,
    second_factor_id character varying(64),
    auth_provider character varying(32) DEFAULT 'google.com'::character varying NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_used_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    uid character varying(128) NOT NULL,
    google_sub character varying(128),
    email character varying(320) NOT NULL,
    display_name character varying(255) NOT NULL,
    status character varying(16) DEFAULT 'active'::character varying NOT NULL,
    role character varying(32) DEFAULT 'user'::character varying NOT NULL,
    tier smallint DEFAULT 2 NOT NULL,
    allowed_sirap_ids text[] DEFAULT '{}'::text[] NOT NULL,
    administered_sirap_ids text[] DEFAULT '{}'::text[] NOT NULL,
    mfa_enrolled_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by character varying(128),
    CONSTRAINT users_administered_sirap_ids_check CHECK ((administered_sirap_ids <@ ARRAY['orinoquia'::text, 'eje-cafetero'::text])),
    CONSTRAINT users_allowed_sirap_ids_check CHECK ((allowed_sirap_ids <@ ARRAY['orinoquia'::text, 'eje-cafetero'::text])),
    CONSTRAINT users_check CHECK (((((role)::text = 'super-admin'::text) AND (tier = 3)) OR (((role)::text <> 'super-admin'::text) AND (tier = 2)))),
    CONSTRAINT users_role_check CHECK (((role)::text = ANY ((ARRAY['user'::character varying, 'sirap-user'::character varying, 'sirap-admin'::character varying, 'super-admin'::character varying])::text[]))),
    CONSTRAINT users_role_matches_scopes CHECK ((((role)::text = 'super-admin'::text) OR (((role)::text = 'user'::text) AND (cardinality(allowed_sirap_ids) = 0) AND (cardinality(administered_sirap_ids) = 0)) OR (((role)::text = 'sirap-user'::text) AND (cardinality(allowed_sirap_ids) > 0) AND (cardinality(administered_sirap_ids) = 0)) OR (((role)::text = 'sirap-admin'::text) AND (cardinality(administered_sirap_ids) > 0) AND (administered_sirap_ids <@ allowed_sirap_ids)))),
    CONSTRAINT users_status_check CHECK (((status)::text = ANY ((ARRAY['active'::character varying, 'denied'::character varying])::text[])))
);


--
-- Name: v_user_directory; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_user_directory AS
 SELECT uid,
    email,
    display_name,
    status,
    updated_at
   FROM public.users
  WHERE ((status)::text = 'active'::text);


--
-- Data for Name: detailed_species_jobs; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: manifest_style_requests; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: saved_solution_scenarios; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: schema_migrations; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.schema_migrations VALUES ('001_initial_postgres.sql', '2026-12-06 21:10:47.914435-05');


--
-- Data for Name: sirap_access_requests; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: totp_used_steps; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: user_mfa_factors; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: user_sessions; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: users; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Name: detailed_species_jobs detailed_species_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.detailed_species_jobs
    ADD CONSTRAINT detailed_species_jobs_pkey PRIMARY KEY (job_id);


--
-- Name: manifest_style_requests manifest_style_requests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.manifest_style_requests
    ADD CONSTRAINT manifest_style_requests_pkey PRIMARY KEY (id);


--
-- Name: saved_solution_scenarios saved_solution_scenarios_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_solution_scenarios
    ADD CONSTRAINT saved_solution_scenarios_pkey PRIMARY KEY (uid, id);


--
-- Name: schema_migrations schema_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.schema_migrations
    ADD CONSTRAINT schema_migrations_pkey PRIMARY KEY (version);


--
-- Name: sirap_access_requests sirap_access_requests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sirap_access_requests
    ADD CONSTRAINT sirap_access_requests_pkey PRIMARY KEY (uid, sirap_id);


--
-- Name: totp_used_steps totp_used_steps_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.totp_used_steps
    ADD CONSTRAINT totp_used_steps_pkey PRIMARY KEY (uid, factor_id, time_step);


--
-- Name: user_mfa_factors user_mfa_factors_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_mfa_factors
    ADD CONSTRAINT user_mfa_factors_pkey PRIMARY KEY (id);


--
-- Name: user_sessions user_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_pkey PRIMARY KEY (session_id);


--
-- Name: user_sessions user_sessions_refresh_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_refresh_token_hash_key UNIQUE (refresh_token_hash);


--
-- Name: users users_google_sub_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_google_sub_key UNIQUE (google_sub);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (uid);


--
-- Name: idx_detailed_species_jobs_status_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_detailed_species_jobs_status_created ON public.detailed_species_jobs USING btree (status, created_at);


--
-- Name: idx_detailed_species_jobs_work_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_detailed_species_jobs_work_key ON public.detailed_species_jobs USING btree (work_key, status);


--
-- Name: idx_saved_scenarios_uid_updated; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_saved_scenarios_uid_updated ON public.saved_solution_scenarios USING btree (uid, updated_at DESC);


--
-- Name: idx_sirap_requests_sirap_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sirap_requests_sirap_status ON public.sirap_access_requests USING btree (sirap_id, status);


--
-- Name: idx_user_mfa_one_active_totp; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_user_mfa_one_active_totp ON public.user_mfa_factors USING btree (uid, factor_type) WHERE ((status)::text = 'active'::text);


--
-- Name: idx_user_mfa_uid_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_mfa_uid_status ON public.user_mfa_factors USING btree (uid, status);


--
-- Name: idx_user_sessions_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_sessions_expires_at ON public.user_sessions USING btree (expires_at);


--
-- Name: idx_user_sessions_uid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_sessions_uid ON public.user_sessions USING btree (uid);


--
-- Name: idx_users_administered_sirap_gin; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_users_administered_sirap_gin ON public.users USING gin (administered_sirap_ids);


--
-- Name: idx_users_allowed_sirap_gin; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_users_allowed_sirap_gin ON public.users USING gin (allowed_sirap_ids);


--
-- Name: idx_users_email_lower; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_users_email_lower ON public.users USING btree (lower((email)::text));


--
-- Name: idx_users_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_users_status ON public.users USING btree (status);


--
-- Name: saved_solution_scenarios saved_solution_scenarios_uid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_solution_scenarios
    ADD CONSTRAINT saved_solution_scenarios_uid_fkey FOREIGN KEY (uid) REFERENCES public.users(uid) ON DELETE CASCADE;


--
-- Name: sirap_access_requests sirap_access_requests_decided_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sirap_access_requests
    ADD CONSTRAINT sirap_access_requests_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES public.users(uid);


--
-- Name: sirap_access_requests sirap_access_requests_uid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sirap_access_requests
    ADD CONSTRAINT sirap_access_requests_uid_fkey FOREIGN KEY (uid) REFERENCES public.users(uid) ON DELETE CASCADE;


--
-- Name: totp_used_steps totp_used_steps_factor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.totp_used_steps
    ADD CONSTRAINT totp_used_steps_factor_id_fkey FOREIGN KEY (factor_id) REFERENCES public.user_mfa_factors(id) ON DELETE CASCADE;


--
-- Name: totp_used_steps totp_used_steps_uid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.totp_used_steps
    ADD CONSTRAINT totp_used_steps_uid_fkey FOREIGN KEY (uid) REFERENCES public.users(uid) ON DELETE CASCADE;


--
-- Name: user_mfa_factors user_mfa_factors_uid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_mfa_factors
    ADD CONSTRAINT user_mfa_factors_uid_fkey FOREIGN KEY (uid) REFERENCES public.users(uid) ON DELETE CASCADE;


--
-- Name: user_sessions user_sessions_second_factor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_second_factor_id_fkey FOREIGN KEY (second_factor_id) REFERENCES public.user_mfa_factors(id) ON DELETE SET NULL;


--
-- Name: user_sessions user_sessions_uid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_uid_fkey FOREIGN KEY (uid) REFERENCES public.users(uid) ON DELETE CASCADE;


--
-- Name: users users_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public.users(uid);


--
-- PostgreSQL database dump complete
--


