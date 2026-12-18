import inspect
import os
import smtplib
import socket
import sys
import types
import unittest
from datetime import datetime, timezone
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# Lightweight stubs ONLY when optional runtime packages are absent in the local test environment.
if "bs4" not in sys.modules:
    try:
        import bs4  # noqa: F401
    except ImportError:
        import re as _re

        bs4_mod = types.ModuleType("bs4")

        class _FakeSoup:
            def __init__(self, markup, parser="html.parser"):
                self._text = _re.sub(r"<[^>]+>", "\n", markup or "")

            def __call__(self, *args, **kwargs):
                return []

            def get_text(self, separator="\n"):
                return self._text

        bs4_mod.BeautifulSoup = _FakeSoup
        sys.modules["bs4"] = bs4_mod

if "dotenv" not in sys.modules:
    try:
        import dotenv  # noqa: F401
    except ImportError:
        dotenv_mod = types.ModuleType("dotenv")
        dotenv_mod.load_dotenv = lambda *args, **kwargs: False
        sys.modules["dotenv"] = dotenv_mod

if "google.cloud.firestore" not in sys.modules:
    try:
        from google.cloud import firestore  # noqa: F401
    except ImportError:
        google_pkg = sys.modules.setdefault("google", types.ModuleType("google"))
        if not hasattr(google_pkg, "__path__"):
            google_pkg.__path__ = []
        cloud_pkg = sys.modules.setdefault("google.cloud", types.ModuleType("google.cloud"))
        if not hasattr(cloud_pkg, "__path__"):
            cloud_pkg.__path__ = []
        fs_mod = types.ModuleType("google.cloud.firestore")
        fs_mod.Client = mock.MagicMock()
        fs_mod.Query = types.SimpleNamespace(DESCENDING="DESCENDING")
        sys.modules["google.cloud.firestore"] = fs_mod
        cloud_pkg.firestore = fs_mod
        google_pkg.cloud = cloud_pkg

        fs_v1 = sys.modules.setdefault(
            "google.cloud.firestore_v1", types.ModuleType("google.cloud.firestore_v1")
        )
        bq_mod = types.ModuleType("google.cloud.firestore_v1.base_query")

        class _FieldFilter:
            def __init__(self, field_path, op_string, value):
                self.field_path = field_path
                self.op_string = op_string
                self.value = value

        bq_mod.FieldFilter = _FieldFilter
        sys.modules["google.cloud.firestore_v1.base_query"] = bq_mod
        fs_v1.base_query = bq_mod

        vec_mod = types.ModuleType("google.cloud.firestore_v1.vector")

        class _Vector:
            def __init__(self, values):
                self.values = list(values)

        vec_mod.Vector = _Vector
        sys.modules["google.cloud.firestore_v1.vector"] = vec_mod
        fs_v1.vector = vec_mod

        bvq_mod = types.ModuleType("google.cloud.firestore_v1.base_vector_query")
        bvq_mod.DistanceMeasure = types.SimpleNamespace(COSINE="COSINE")
        sys.modules["google.cloud.firestore_v1.base_vector_query"] = bvq_mod
        fs_v1.base_vector_query = bvq_mod

if "google.adk" not in sys.modules:
    try:
        import google.adk  # noqa: F401
    except ImportError:
        google_pkg = sys.modules.setdefault("google", types.ModuleType("google"))
        if not hasattr(google_pkg, "__path__"):
            google_pkg.__path__ = []
        adk_pkg = types.ModuleType("google.adk")
        adk_pkg.__path__ = []
        agents_mod = types.ModuleType("google.adk.agents")
        agents_mod.__path__ = []

        class _FakeLlmAgent:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)

        class _FakeRunConfig:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)

        class _FakeToolThreadPoolConfig:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)

        run_config_mod = types.ModuleType("google.adk.agents.run_config")
        run_config_mod.RunConfig = _FakeRunConfig
        run_config_mod.ToolThreadPoolConfig = _FakeToolThreadPoolConfig

        agents_mod.LlmAgent = _FakeLlmAgent
        agents_mod.RunConfig = _FakeRunConfig
        agents_mod.run_config = run_config_mod

        runners_mod = types.ModuleType("google.adk.runners")
        runners_mod.Runner = mock.MagicMock()

        sessions_mod = types.ModuleType("google.adk.sessions")
        sessions_mod.InMemorySessionService = mock.MagicMock()

        adk_pkg.agents = agents_mod
        adk_pkg.runners = runners_mod
        adk_pkg.sessions = sessions_mod
        google_pkg.adk = adk_pkg
        sys.modules["google.adk"] = adk_pkg
        sys.modules["google.adk.agents"] = agents_mod
        sys.modules["google.adk.agents.run_config"] = run_config_mod
        sys.modules["google.adk.runners"] = runners_mod
        sys.modules["google.adk.sessions"] = sessions_mod

if "google.genai" not in sys.modules:
    try:
        import google.genai  # noqa: F401
    except ImportError:
        google_pkg = sys.modules.setdefault("google", types.ModuleType("google"))
        if not hasattr(google_pkg, "__path__"):
            google_pkg.__path__ = []
        genai_mod = types.ModuleType("google.genai")
        genai_mod.Client = mock.MagicMock()
        genai_types = types.ModuleType("google.genai.types")
        genai_types.HttpOptions = lambda **kwargs: types.SimpleNamespace(**kwargs)
        genai_types.EmbedContentConfig = lambda **kwargs: types.SimpleNamespace(**kwargs)
        genai_types.GoogleSearch = lambda **kwargs: types.SimpleNamespace(**kwargs)
        genai_types.Tool = lambda **kwargs: types.SimpleNamespace(**kwargs)
        genai_types.GenerateContentConfig = lambda **kwargs: types.SimpleNamespace(**kwargs)
        genai_types.Content = lambda **kwargs: types.SimpleNamespace(**kwargs)
        genai_types.Part = type(
            "Part",
            (),
            {
                "__init__": lambda self, **kwargs: self.__dict__.update(kwargs),
                "from_bytes": staticmethod(lambda **kwargs: types.SimpleNamespace(**kwargs)),
            },
        )
        genai_mod.types = genai_types
        google_pkg.genai = genai_mod
        sys.modules["google.genai"] = genai_mod
        sys.modules["google.genai.types"] = genai_types

from news_agent import (
    genai_config,
    mailer,
    memory as memory_mod,
    reasoning as reasoning_mod,
    scraper,
    search as search_mod,
)
from adk_news_agent import agents as adk_agents, main as adk_main, tools as adk_tools


class FakeSMTPServer:
    def __init__(self, auth_error=None, quit_error=None, refused=None, features=None):
        self.auth_error = auth_error
        self.quit_error = quit_error
        self.refused = refused or {}
        self.esmtp_features = {}
        self._advertised_features = (
            features if features is not None else {"auth": "LOGIN PLAIN XOAUTH2"}
        )
        self.ehlo_called = False
        self.auth_calls = []
        self.login_calls = []
        self.sent_messages = []
        self.closed = False

    def ehlo(self):
        self.ehlo_called = True
        self.esmtp_features = dict(self._advertised_features)
        return (250, b"ok")

    def auth(self, mechanism, authobject, *, initial_response_ok=True):
        self.auth_calls.append((mechanism, authobject(), initial_response_ok))
        if self.auth_error:
            raise self.auth_error
        return (235, b"2.7.0 Accepted")

    def login(self, user, password):
        self.login_calls.append((user, password))
        if self.auth_error:
            raise self.auth_error
        return (235, b"2.7.0 Accepted")

    def send_message(self, msg, from_addr=None, to_addrs=None):
        self.sent_messages.append((msg, from_addr, list(to_addrs or [])))
        return dict(self.refused)

    def quit(self):
        if self.quit_error:
            raise self.quit_error
        return (221, b"bye")

    def close(self):
        self.closed = True


class GenAIConfigTests(unittest.TestCase):
    def test_configure_adk_environment_pops_conflicting_api_keys_in_vertex_mode(self):
        env = {
            "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
            "GOOGLE_CLOUD_PROJECT": "proj-123",
            "GOOGLE_API_KEY": "stale-key",
            "GEMINI_API_KEY": "stale-gemini-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            use_vertex, proj, loc = genai_config.configure_adk_environment()
            self.assertTrue(use_vertex)
            self.assertEqual(proj, "proj-123")
            self.assertEqual(loc, "global")
            self.assertNotIn("GOOGLE_API_KEY", os.environ)
            self.assertNotIn("GEMINI_API_KEY", os.environ)

    def test_create_genai_client_shields_vertex_from_lingering_api_key(self):
        observed_env = {}

        def _fake_client(**kwargs):
            observed_env["kwargs"] = kwargs
            observed_env["had_google_key"] = "GOOGLE_API_KEY" in os.environ
            observed_env["had_gemini_key"] = "GEMINI_API_KEY" in os.environ
            return mock.MagicMock()

        env = {
            "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
            "GOOGLE_CLOUD_PROJECT": "proj-123",
            "GOOGLE_API_KEY": "stale-key",
            "GEMINI_API_KEY": "stale-gemini-key",
        }
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch("google.genai.Client", side_effect=_fake_client),
        ):
            _, use_vertex, proj, loc = genai_config.create_genai_client(api_key="stale-key")
            self.assertTrue(use_vertex)
            self.assertEqual(proj, "proj-123")
            self.assertEqual(loc, "global")
            self.assertFalse(observed_env["had_google_key"])
            self.assertFalse(observed_env["had_gemini_key"])
            self.assertTrue(observed_env["kwargs"]["vertexai"])
            # Keys restored after client creation for caller isolation
            self.assertEqual(os.environ.get("GOOGLE_API_KEY"), "stale-key")

    def test_extract_response_text_skips_thoughts_and_never_leaks_thought_only(self):
        thought_only = types.SimpleNamespace(
            candidates=[
                types.SimpleNamespace(
                    content=types.SimpleNamespace(
                        parts=[types.SimpleNamespace(text="internal reasoning", thought=True)]
                    )
                )
            ],
            text="should not leak",
        )
        self.assertEqual(genai_config.extract_response_text(thought_only), "")

        mixed = types.SimpleNamespace(
            candidates=[
                types.SimpleNamespace(
                    content=types.SimpleNamespace(
                        parts=[
                            types.SimpleNamespace(text="secret thought", thought=True),
                            types.SimpleNamespace(text="<p>Boletín</p>", thought=False),
                        ]
                    )
                )
            ],
            text=None,
        )
        self.assertEqual(genai_config.extract_response_text(mixed), "<p>Boletín</p>")


class MailerTests(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("TEST_RECIPIENT_OVERRIDE", None)

    def test_single_shot_auth_plain_preserves_535_after_ehlo(self):
        auth_err = smtplib.SMTPAuthenticationError(535, b"5.7.8 BadCredentials")
        fake_server = FakeSMTPServer(auth_error=auth_err)

        with mock.patch("news_agent.mailer.smtplib.SMTP_SSL", return_value=fake_server):
            with self.assertRaises(mailer.EmailDeliveryError) as ctx:
                mailer.send_email(
                    " sender@example.com \n",
                    " secret-pass \n",
                    "Resumen Diario: Cuba",
                    "<p>Contenido válido del boletín diario de noticias de Cuba.</p>",
                    is_html=True,
                    raise_on_error=True,
                )

        self.assertTrue(fake_server.ehlo_called)
        self.assertEqual(len(fake_server.auth_calls), 1)
        self.assertEqual(fake_server.auth_calls[0][0], "PLAIN")
        self.assertEqual(fake_server.auth_calls[0][1], "\0sender@example.com\0secret-pass")
        self.assertEqual(fake_server.login_calls, [])
        self.assertIn("535", str(ctx.exception))

    def test_override_sets_header_to_and_fails_closed_on_empty_or_malformed(self):
        fake_server = FakeSMTPServer()
        with mock.patch.dict(os.environ, {"TEST_RECIPIENT_OVERRIDE": "tester@example.com"}):
            with mock.patch("news_agent.mailer.smtplib.SMTP_SSL", return_value=fake_server):
                ok = mailer.send_email(
                    "prod-sender@example.com",
                    "pass",
                    "Resumen Diario: Cuba",
                    "<p>Párrafo 1</p><p>Párrafo 2</p>",
                    to_email="prod-sender@example.com",
                    bcc_emails=["external@example.com"],
                    is_html=True,
                    raise_on_error=True,
                )

        self.assertTrue(ok)
        msg, from_addr, to_addrs = fake_server.sent_messages[0]
        self.assertEqual(from_addr, "prod-sender@example.com")
        self.assertEqual(msg["To"], "tester@example.com")
        self.assertEqual(to_addrs, ["tester@example.com"])
        # Plain-text part must separate block elements with newline
        plain_part = msg.get_payload()[0].get_payload(decode=True).decode("utf-8")
        self.assertEqual(plain_part, "Párrafo 1\nPárrafo 2")

        for bad in ("", "   ", "; , ", "not-an-email", "good@example.com;bad_token"):
            with mock.patch.dict(os.environ, {"TEST_RECIPIENT_OVERRIDE": bad}):
                with mock.patch("news_agent.mailer.smtplib.SMTP_SSL", return_value=FakeSMTPServer()) as smtp_cls:
                    with self.assertRaises(mailer.EmailDeliveryError):
                        mailer.send_email(
                            "prod@example.com",
                            "pass",
                            "Subj",
                            "<p>Body</p>",
                            is_html=True,
                            raise_on_error=True,
                        )
                    smtp_cls.assert_not_called()

    def test_partial_recipient_refusal_hides_raw_email_and_post_send_quit_error_succeeds(self):
        refused_server = FakeSMTPServer(refused={"secret_bcc@example.com": (550, b"User unknown")})
        with mock.patch("news_agent.mailer.smtplib.SMTP_SSL", return_value=refused_server):
            with self.assertRaises(mailer.EmailDeliveryError) as ctx:
                mailer.send_email(
                    "prod@example.com",
                    "pass",
                    "Subj",
                    "<p>Body text</p>",
                    bcc_emails=["secret_bcc@example.com"],
                    is_html=True,
                    raise_on_error=True,
                )
        err_text = str(ctx.exception)
        self.assertIn("SMTP partial refusal", err_text)
        self.assertIn("550", err_text)
        self.assertNotIn("secret_bcc@example.com", err_text)

        quit_err_server = FakeSMTPServer(quit_error=TimeoutError("QUIT timeout"))
        with mock.patch("news_agent.mailer.smtplib.SMTP_SSL", return_value=quit_err_server):
            ok = mailer.send_email(
                "prod@example.com",
                "pass",
                "Subj",
                "```html\n<p>Clean body</p>\n```",
                is_html=True,
                raise_on_error=True,
            )
        self.assertTrue(ok)
        self.assertTrue(quit_err_server.closed)

    def test_crlf_injection_in_subject_blocked(self):
        with mock.patch("news_agent.mailer.smtplib.SMTP_SSL") as smtp_cls:
            with self.assertRaises(mailer.EmailDeliveryError):
                mailer.send_email(
                    "prod@example.com",
                    "pass",
                    "Subject\r\nBcc: attacker@evil.com",
                    "<p>Body</p>",
                    is_html=True,
                    raise_on_error=True,
                )
            smtp_cls.assert_not_called()


class ScraperTests(unittest.TestCase):
    def test_ssrf_blocks_metadata_private_multicast_and_ipv4_mapped_ipv6(self):
        for bad_url in (
            "file:///etc/passwd",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://localhost/admin",
        ):
            with self.assertRaises(ValueError):
                scraper.validate_public_http_url(bad_url)

        for bad_ip in ("169.254.169.254", "224.0.0.1", "::ffff:169.254.169.254", "10.0.0.1"):
            family = socket.AF_INET6 if ":" in bad_ip else socket.AF_INET
            sockaddr = (bad_ip, 80, 0, 0) if family == socket.AF_INET6 else (bad_ip, 80)
            with mock.patch(
                "news_agent.scraper.socket.getaddrinfo",
                return_value=[(family, socket.SOCK_STREAM, 6, "", sockaddr)],
            ):
                with self.assertRaises(ValueError):
                    scraper.validate_public_http_url("https://evil.example.com/a")

    def test_redirect_to_403_preserves_canonical_final_url_and_caps_bytes(self):
        redirect_resp = mock.MagicMock()
        redirect_resp.__enter__.return_value = redirect_resp
        redirect_resp.status_code = 302
        redirect_resp.headers = {"Location": "https://news.example.com/articulo-final"}

        blocked_resp = mock.MagicMock()
        blocked_resp.__enter__.return_value = blocked_resp
        blocked_resp.status_code = 403
        blocked_resp.headers = {"Content-Type": "text/html"}

        fake_session = mock.MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.side_effect = [redirect_resp, blocked_resp]

        with (
            mock.patch("news_agent.scraper.validate_public_http_url", return_value=["93.184.216.34"]),
            mock.patch("news_agent.scraper.requests.Session", return_value=fake_session),
        ):
            text, final_url = scraper.extract_content_with_metadata("https://redirect.example.com/go")

        self.assertFalse(fake_session.trust_env)
        self.assertEqual(text, "")
        self.assertEqual(final_url, "https://news.example.com/articulo-final")

        # Non-text Content-Type must be skipped cleanly
        pdf_resp = mock.MagicMock()
        pdf_resp.__enter__.return_value = pdf_resp
        pdf_resp.status_code = 200
        pdf_resp.headers = {"Content-Type": "application/pdf"}
        fake_session2 = mock.MagicMock()
        fake_session2.__enter__.return_value = fake_session2
        fake_session2.get.return_value = pdf_resp

        with (
            mock.patch("news_agent.scraper.validate_public_http_url", return_value=["93.184.216.34"]),
            mock.patch("news_agent.scraper.requests.Session", return_value=fake_session2),
        ):
            text_pdf, final_pdf = scraper.extract_content_with_metadata("https://news.example.com/doc.pdf")
        self.assertEqual(text_pdf, "")
        self.assertEqual(final_pdf, "https://news.example.com/doc.pdf")

        # Byte cap must truncate streamed body cleanly
        big_resp = mock.MagicMock()
        big_resp.__enter__.return_value = big_resp
        big_resp.status_code = 200
        big_resp.headers = {"Content-Type": "text/html; charset=utf-8"}
        big_resp.encoding = "utf-8"
        big_resp.iter_content.return_value = [b"A" * 50, b"B" * 50]
        fake_session3 = mock.MagicMock()
        fake_session3.__enter__.return_value = fake_session3
        fake_session3.get.return_value = big_resp

        with (
            mock.patch("news_agent.scraper.validate_public_http_url", return_value=["93.184.216.34"]),
            mock.patch("news_agent.scraper.requests.Session", return_value=fake_session3),
        ):
            text_capped, _ = scraper.extract_content_with_metadata(
                "https://news.example.com/big", max_bytes=60
            )
        self.assertEqual(len(text_capped), 60)


class SearchTests(unittest.TestCase):
    def test_ddgs_v9_non_context_manager_and_legacy_cm_both_work(self):
        class _DDGSv9:
            def __init__(self, timeout=None):
                self.timeout = timeout

            def news(self, query, **kwargs):
                return [
                    {"title": "Nota 1", "url": "https://example.com/1", "body": "Resumen 1"},
                    {"title": "Bad", "url": "javascript:alert(1)", "body": "x"},
                ]

        with mock.patch("news_agent.search.DDGS", _DDGSv9):
            res = search_mod.search_news("Cuba hoy")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["url"], "https://example.com/1")


class MemoryTests(unittest.TestCase):
    def test_memory_atomic_batch_768d_embeddings_and_compact_summaries(self):
        fake_client = mock.MagicMock()
        fake_embed_resp = types.SimpleNamespace(
            embeddings=[types.SimpleNamespace(values=[0.1] * 768)]
        )
        fake_client.models.embed_content.return_value = fake_embed_resp

        fake_db = mock.MagicMock()
        fake_batch = mock.MagicMock()
        fake_db.batch.return_value = fake_batch
        fake_summary_ref = types.SimpleNamespace(id="doc-atomic-1")
        fake_db.collection.return_value.document.return_value = fake_summary_ref

        env = {
            "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
            "GOOGLE_CLOUD_PROJECT": "proj-1",
            "GOOGLE_CLOUD_LOCATION": "global",
        }
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch("news_agent.memory.create_genai_client", return_value=(fake_client, True, "proj-1", "global")),
            mock.patch("news_agent.memory.firestore.Client", return_value=fake_db),
        ):
            mem = memory_mod.NewsMemory()
            self.assertEqual(mem.embedding_model, "gemini-embedding-001")
            ok = mem.save_summary(["Tema 1", "Tema 2"], "<p>Resumen</p>", "hash-1")
            self.assertTrue(ok)
            self.assertEqual(fake_client.models.embed_content.call_count, 2)
            # 1 summary + 2 topic docs committed in one atomic batch
            self.assertEqual(fake_batch.set.call_count, 3)
            fake_batch.commit.assert_called_once()

            # 100% embedding failure MUST NOT commit any orphan summary doc!
            fake_batch.reset_mock()
            fake_client.models.embed_content.side_effect = RuntimeError("404 NOT_FOUND")
            ok_fail = mem.save_summary(["Tema 1"], "<p>Resumen</p>", "hash-2")
            self.assertFalse(ok_fail)
            fake_batch.commit.assert_not_called()

            # Test get_recent_summaries_compact strips raw summary_text HTML
            doc = mock.MagicMock()
            doc.to_dict.return_value = {
                "timestamp": datetime(2026, 12, 17, 11, 0, tzinfo=timezone.utc),
                "topics_covered": ["Tema A"],
                "summary_text": "<html>" + ("X" * 5000) + "</html>",
                "news_hash": "abc",
            }
            fake_db.collection.return_value.where.return_value.order_by.return_value.stream.return_value = [doc]
            compact = mem.get_recent_summaries_compact(days=3)
            self.assertEqual(len(compact), 1)
            self.assertNotIn("summary_text", compact[0])
            self.assertEqual(compact[0]["topics_covered"], ["Tema A"])

            # Test find_similar_topics passes distance_threshold
            fake_client.models.embed_content.side_effect = None
            fake_client.models.embed_content.return_value = fake_embed_resp
            sim_doc = mock.MagicMock()
            sim_doc.to_dict.return_value = {"topic": "Energía Cuba"}
            fake_db.collection.return_value.find_nearest.return_value.stream.return_value = [sim_doc]
            similar = mem.find_similar_topics("Apagones Cuba", limit=3, threshold=0.8)
            self.assertEqual(similar, ["Energía Cuba"])
            self.assertAlmostEqual(
                fake_db.collection.return_value.find_nearest.call_args.kwargs["distance_threshold"],
                0.2,
            )

    def test_memory_defaults_embedding_location_to_regional_when_llm_is_global(self):
        fake_client = mock.MagicMock()
        fake_db = mock.MagicMock()

        # 1. GOOGLE_CLOUD_LOCATION=global without EMBEDDING_LOCATION must fall back to regional us-central1
        env_global = {
            "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
            "GOOGLE_CLOUD_PROJECT": "proj-1",
            "GOOGLE_CLOUD_LOCATION": "global",
        }
        with (
            mock.patch.dict(os.environ, env_global, clear=True),
            mock.patch(
                "news_agent.memory.create_genai_client",
                return_value=(fake_client, True, "proj-1", "us-central1"),
            ) as create_mock,
            mock.patch("news_agent.memory.firestore.Client", return_value=fake_db),
        ):
            memory_mod.NewsMemory()
            self.assertEqual(create_mock.call_args.kwargs["location"], "us-central1")

        # 2. Explicit EMBEDDING_LOCATION overrides default
        env_explicit = {
            "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
            "GOOGLE_CLOUD_PROJECT": "proj-1",
            "GOOGLE_CLOUD_LOCATION": "global",
            "EMBEDDING_LOCATION": "europe-west1",
        }
        with (
            mock.patch.dict(os.environ, env_explicit, clear=True),
            mock.patch(
                "news_agent.memory.create_genai_client",
                return_value=(fake_client, True, "proj-1", "europe-west1"),
            ) as create_mock,
            mock.patch("news_agent.memory.firestore.Client", return_value=fake_db),
        ):
            memory_mod.NewsMemory()
            self.assertEqual(create_mock.call_args.kwargs["location"], "europe-west1")

        # 3. Non-global GOOGLE_CLOUD_LOCATION is preserved when EMBEDDING_LOCATION is unset
        env_regional = {
            "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
            "GOOGLE_CLOUD_PROJECT": "proj-1",
            "GOOGLE_CLOUD_LOCATION": "us-east1",
        }
        with (
            mock.patch.dict(os.environ, env_regional, clear=True),
            mock.patch(
                "news_agent.memory.create_genai_client",
                return_value=(fake_client, True, "proj-1", "us-east1"),
            ) as create_mock,
            mock.patch("news_agent.memory.firestore.Client", return_value=fake_db),
        ):
            memory_mod.NewsMemory()
            self.assertEqual(create_mock.call_args.kwargs["location"], "us-east1")


class AdkToolsAndPipelineTests(unittest.TestCase):
    def setUp(self):
        adk_tools.reset_run_state()
        adk_tools.reset_clients()

    def tearDown(self):
        adk_tools.reset_run_state()
        adk_tools.reset_clients()

    def test_tool_signatures_isolate_recipients_and_persisted_body(self):
        self.assertEqual(list(inspect.signature(adk_tools.send_email).parameters.keys()), ["subject", "body"])
        self.assertEqual(list(inspect.signature(adk_tools.save_summary).parameters.keys()), ["topics"])

    def test_send_email_idempotency_security_guards_and_save_order(self):
        valid_html = (
            "<html><body><h1>Resumen Diario: Cuba</h1>"
            "<p>Análisis completo y verificado sobre los principales acontecimientos de hoy en Cuba.</p>"
            "<a href='https://oncubanews.com/cuba/test'>Leer más</a></body></html>"
        )
        bad_redirect_html = (
            "<html><body><h1>Resumen Diario: Cuba</h1>"
            "<p>Análisis completo sobre Cuba con un enlace redirect prohibido por política interna.</p>"
            "<a href='https://vertexaisearch.cloud.google.com/grounding-api-redirect/ABC'>Leer más</a></body></html>"
        )
        xss_html = (
            "<html><body><h1>Resumen Diario: Cuba</h1>"
            "<p>Análisis completo sobre Cuba con un script malicioso inyectado desde artículo web.</p>"
            "<script>alert(1)</script></body></html>"
        )

        # 1. save_summary before send_email and with empty topics MUST be rejected
        self.assertIn("non-empty", adk_tools.save_summary([]).lower())
        self.assertIn("cannot save summary", adk_tools.save_summary(["Tema 1"]).lower())

        env = {
            "GMAIL_USER": "sender@example.com",
            "GMAIL_PASSWORD": "app-password",
            "BCC_EMAILS": "reader1@example.com; reader2@example.com",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop("SKIP_MEMORY_WRITE", None)

            # 2. Grounding redirect and <script> HTML MUST be rejected before SMTP
            with mock.patch("adk_news_agent.tools.legacy_send_email") as send_mock:
                self.assertIn("grounding redirect", adk_tools.send_email("Resumen Diario: Cuba", bad_redirect_html).lower())
                self.assertIn("forbidden active content", adk_tools.send_email("Resumen Diario: Cuba", xss_html).lower())
                send_mock.assert_not_called()

            # 3. Valid send succeeds once; second call is idempotent no-op
            with mock.patch("adk_news_agent.tools.legacy_send_email", return_value=True) as send_mock:
                res1 = adk_tools.send_email("Resumen Diario: Cuba", valid_html)
                res2 = adk_tools.send_email("Resumen Diario: Cuba", valid_html)
                self.assertEqual(res1, "Email sent successfully.")
                self.assertIn("already sent", res2.lower())
                send_mock.assert_called_once()
                self.assertEqual(
                    send_mock.call_args.kwargs["bcc_emails"],
                    ["reader1@example.com", "reader2@example.com"],
                )

            # 4. save_summary persists exact delivered body + SHA-256 and enforces idempotency
            fake_mem = mock.MagicMock()
            fake_mem.save_summary.return_value = True
            with mock.patch("adk_news_agent.tools._get_memory", return_value=fake_mem):
                s1 = adk_tools.save_summary(["Tema A", "Tema B"])
                s2 = adk_tools.save_summary(["Tema A", "Tema B"])
                self.assertEqual(s1, "Summary saved to memory.")
                self.assertIn("already saved", s2.lower())
                fake_mem.save_summary.assert_called_once()
                saved_topics, saved_body, saved_hash = fake_mem.save_summary.call_args.args
                self.assertEqual(saved_topics, ["Tema A", "Tema B"])
                self.assertIn("Resumen Diario: Cuba", saved_body)
                self.assertEqual(len(saved_hash), 64)

    def test_permanent_auth_and_partial_refusal_block_retry_storm(self):
        valid_html = (
            "<p>Resumen completo de las cinco noticias principales de Cuba de hoy con enlaces directos.</p>"
        )
        env = {"GMAIL_USER": "sender@example.com", "GMAIL_PASSWORD": "bad"}
        for err_msg in (
            "SMTP auth error 535: BadCredentials",
            "SMTP partial refusal (1 recipient(s) rejected, codes=[550]; message delivered to remaining recipients; do not retry).",
        ):
            adk_tools.reset_run_state()
            with mock.patch.dict(os.environ, env, clear=False):
                with mock.patch(
                    "adk_news_agent.tools.legacy_send_email",
                    side_effect=mailer.EmailDeliveryError(err_msg),
                ) as send_mock:
                    r1 = adk_tools.send_email("Resumen Diario: Cuba", valid_html)
                    r2 = adk_tools.send_email("Resumen Diario: Cuba", valid_html)
                    self.assertIn("Failed to send email", r1)
                    self.assertIn("permanent", r2.lower())
                    send_mock.assert_called_once()

    def test_skip_memory_write_prevents_firestore_mutation(self):
        valid_html = (
            "<p>Resumen completo de las cinco noticias principales de Cuba de hoy con enlaces directos.</p>"
        )
        env = {
            "GMAIL_USER": "sender@example.com",
            "GMAIL_PASSWORD": "pass",
            "SKIP_MEMORY_WRITE": "true",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            with mock.patch("adk_news_agent.tools.legacy_send_email", return_value=True):
                adk_tools.send_email("Resumen Diario: Cuba", valid_html)
            fake_mem = mock.MagicMock()
            with mock.patch("adk_news_agent.tools._get_memory", return_value=fake_mem):
                res = adk_tools.save_summary(["Tema 1"])
                self.assertIn("SKIP_MEMORY_WRITE", res)
                fake_mem.save_summary.assert_not_called()

    def test_serpapi_trends_scrubs_raw_and_encoded_secrets(self):
        from urllib.parse import quote_plus

        dummy_token = " ".join(["fake+tok", "000=demo"])
        encoded_token = quote_plus(dummy_token)
        with mock.patch.dict(os.environ, {"CUBA_NEWS_SERPAPI_KEY": f" {dummy_token}\n"}):
            with mock.patch(
                "adk_news_agent.tools.requests.get",
                side_effect=RuntimeError(
                    f"401 for https://serpapi.com/search?api_key={encoded_token}&q=cuba"
                ),
            ):
                res = adk_tools.get_google_trends(limit=99)
        self.assertTrue(res.startswith("Error"))
        self.assertNotIn(dummy_token, res)
        self.assertNotIn(encoded_token, res)

    def test_economic_indicators_truncates_or_returns_safe_chart_fallback(self):
        with mock.patch(
            "adk_news_agent.tools.extract_content_with_metadata",
            return_value=("", "https://eltoque.com/403"),
        ):
            res = adk_tools.get_economic_indicators()
        self.assertIn("https://wa.cambiocuba.money/trmi.png", res)
        self.assertIn("WITHOUT inventing", res)

        long_rates = "USD 350 CUP " + ("X" * 6000)
        with mock.patch(
            "adk_news_agent.tools.extract_content_with_metadata",
            return_value=(long_rates, "https://www.martinoticias.com/rates"),
        ):
            res2 = adk_tools.get_economic_indicators()
        self.assertLessEqual(len(res2), adk_tools.MAX_ECONOMIC_CHARS + 20)

    def test_agent_uses_callable_instruction_provider_and_gemini_4_hydrogen(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            agent = adk_agents.create_agents()
        self.assertEqual(agent.model, "gemini-4-hydrogen")
        self.assertTrue(callable(agent.instruction))
        rendered = agent.instruction(None)
        self.assertIn("Google Gemini (gemini-4-hydrogen)", rendered)
        self.assertIn("international journalist", rendered)
        self.assertIn("Source Reliability", rendered)
        self.assertIn("Phase 1: Research", rendered)

    def test_main_exits_nonzero_when_email_not_sent_or_memory_not_saved(self):
        env = {
            "GMAIL_USER": "sender@example.com",
            "GMAIL_PASSWORD": "pass",
            "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
            "GOOGLE_CLOUD_PROJECT": "proj-1",
            "MAX_LLM_CALLS": "",
            "AGENT_TIMEOUT_SECONDS": "",
        }

        async def _unsent():
            return adk_tools.RunState(email_sent=False, email_error="SMTP auth error 535")

        async def _sent_but_unsaved():
            return adk_tools.RunState(email_sent=True, summary_saved=False)

        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch("adk_news_agent.main.run_agent", side_effect=_unsent):
                with self.assertRaises(SystemExit) as ctx:
                    adk_main.main()
            self.assertEqual(ctx.exception.code, 1)

            with mock.patch("adk_news_agent.main.run_agent", side_effect=_sent_but_unsaved):
                with self.assertRaises(SystemExit) as ctx2:
                    adk_main.main()
            self.assertEqual(ctx2.exception.code, 1)

            os.environ["SKIP_MEMORY_WRITE"] = "true"
            with mock.patch("adk_news_agent.main.run_agent", side_effect=_sent_but_unsaved):
                adk_main.run()


class ReasoningTests(unittest.TestCase):
    def test_grounded_search_resolves_grounding_chunk_redirects(self):
        fake_client = mock.MagicMock()
        chunk = types.SimpleNamespace(
            web=types.SimpleNamespace(
                uri="https://vertexaisearch.cloud.google.com/grounding-api-redirect/XYZ",
                title="Artículo Cuba",
            )
        )
        resp = types.SimpleNamespace(
            candidates=[
                types.SimpleNamespace(
                    content=types.SimpleNamespace(
                        parts=[
                            types.SimpleNamespace(text="thought", thought=True),
                            types.SimpleNamespace(
                                text="Noticia en https://oncubanews.com/cuba/nota-1",
                                thought=False,
                            ),
                        ]
                    ),
                    grounding_metadata=types.SimpleNamespace(grounding_chunks=[chunk]),
                )
            ]
        )
        fake_client.models.generate_content.return_value = resp

        redirect_resp = mock.MagicMock()
        redirect_resp.__enter__.return_value = redirect_resp
        redirect_resp.headers = {"Location": "https://diariodecuba.com/cuba/nota-2"}
        fake_session = mock.MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.return_value = redirect_resp

        with (
            mock.patch(
                "news_agent.reasoning.create_genai_client",
                return_value=(fake_client, True, "proj-1", "global"),
            ),
            mock.patch("news_agent.reasoning.requests.Session", return_value=fake_session),
            mock.patch("news_agent.reasoning.validate_public_http_url", return_value=["93.184.216.34"]),
        ):
            r = reasoning_mod.NewsReasoning()
            self.assertEqual(r.model_name, "gemini-4-hydrogen")
            results = r.grounded_search(["Cuba hoy"])

        urls = [item["url"] for item in results]
        self.assertEqual(
            urls,
            ["https://diariodecuba.com/cuba/nota-2", "https://oncubanews.com/cuba/nota-1"],
        )
        self.assertFalse(any("vertexaisearch.cloud.google.com" in u for u in urls))


if __name__ == "__main__":
    unittest.main()
