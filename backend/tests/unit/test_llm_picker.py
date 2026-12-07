import pytest
from unittest.mock import patch

from app.llm.picker import (
    OllamaChat,
    extract_json_text,
    extract_text_content,
    pick_llm,
)
from langchain_groq import ChatGroq
from langchain_google_genai import ChatGoogleGenerativeAI


def test_pick_llm_invalid_level():
    with pytest.raises(ValueError, match="level must be"):
        pick_llm("ultra_high")


def test_pick_llm_gemini_explicit():
    with patch("app.llm.picker.settings") as mock_settings:
        mock_settings.GEMINI_API_KEY = "test_gemini_key"
        mock_settings.GEMINI_MODEL = "gemini-2.5-flash"
        mock_settings.LLM_PROVIDER = "gemini"

        llm = pick_llm("medium", provider="gemini")
        assert isinstance(llm, ChatGoogleGenerativeAI)
        assert llm.model == "gemini-2.5-flash"
        assert llm.temperature == 0.3


def test_pick_llm_groq_explicit():
    with patch("app.llm.picker.settings") as mock_settings:
        mock_settings.GROQ_API_KEY = "test_groq_key"
        mock_settings.GROQ_MODEL = "qwen/qwen3.8-27b"
        mock_settings.LLM_PROVIDER = "groq"

        llm = pick_llm("low", provider="groq")
        assert isinstance(llm, ChatGroq)
        assert llm.model_name == "qwen/qwen3.8-27b"
        assert llm.temperature == 0.1


def test_pick_llm_ollama_explicit():
    with patch("app.llm.picker.settings") as mock_settings:
        mock_settings.OLLAMA_BASE_URL = "http://localhost:11434"
        mock_settings.LLM_PROVIDER = "ollama"

        llm = pick_llm("high", provider="ollama")
        assert isinstance(llm, OllamaChat)
        assert llm.temperature == 0.5


def test_pick_llm_auto_prefers_gemini_when_key_present():
    with patch("app.llm.picker.settings") as mock_settings:
        mock_settings.GEMINI_API_KEY = "test_gemini_key"
        mock_settings.GEMINI_MODEL = "gemini-2.5-flash"
        mock_settings.GROQ_API_KEY = "test_groq_key"
        mock_settings.LLM_PROVIDER = "auto"

        llm = pick_llm("medium")
        assert isinstance(llm, ChatGoogleGenerativeAI)


def test_pick_llm_auto_falls_back_to_groq_when_no_gemini():
    with patch("app.llm.picker.settings") as mock_settings:
        mock_settings.GEMINI_API_KEY = ""
        mock_settings.GROQ_API_KEY = "test_groq_key"
        mock_settings.GROQ_MODEL = "qwen/qwen3.8-27b"
        mock_settings.LLM_PROVIDER = "auto"

        llm = pick_llm("medium")
        assert isinstance(llm, ChatGroq)


def test_pick_llm_auto_falls_back_to_ollama_when_no_cloud_keys():
    with patch("app.llm.picker.settings") as mock_settings:
        mock_settings.GEMINI_API_KEY = ""
        mock_settings.GROQ_API_KEY = ""
        mock_settings.LLM_PROVIDER = "auto"
        mock_settings.OLLAMA_BASE_URL = "http://localhost:11434"

        llm = pick_llm("medium")
        assert isinstance(llm, OllamaChat)


def test_extract_text_content_handles_string_and_gemini_blocks():
    class DummyMsg:
        def __init__(self, content):
            self.content = content

    assert extract_text_content(DummyMsg("plain text")) == "plain text"
    assert extract_text_content(None) == ""
    blocks = [
        {"type": "thinking", "thinking": "internal thoughts {not json}", "text": "skip"},
        {
            "type": "text",
            "text": '```json\n{"job_title": "Agentic AI Intern"}\n```',
            "extras": {"signature": "abc"},
        },
    ]
    extracted = extract_text_content(DummyMsg(blocks))
    assert "internal thoughts" not in extracted
    assert '"job_title": "Agentic AI Intern"' in extracted
    assert extract_json_text(DummyMsg(blocks)) == '{"job_title": "Agentic AI Intern"}'


def test_configure_langsmith_env():
    import os
    from unittest.mock import patch
    from app.config.settings import Settings, configure_langsmith_env

    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in {
            "LANGSMITH_TRACING",
            "LANGCHAIN_TRACING_V2",
            "LANGSMITH_ENDPOINT",
            "LANGCHAIN_ENDPOINT",
            "LANGSMITH_API_KEY",
            "LANGCHAIN_API_KEY",
            "LANGSMITH_PROJECT",
            "LANGCHAIN_PROJECT",
        }
    }

    with patch.dict(os.environ, clean_env, clear=True):
        cfg = Settings(
            LANGSMITH_TRACING="true",
            LANGSMITH_ENDPOINT="https://api.smith.langchain.com",
            LANGSMITH_API_KEY="lsv2_test_key",
            LANGSMITH_PROJECT="careercraftAI",
        )
        configure_langsmith_env(cfg)

        assert os.environ["LANGSMITH_TRACING"] == "true"
        assert os.environ["LANGCHAIN_TRACING_V2"] == "true"
        assert os.environ["LANGSMITH_ENDPOINT"] == "https://api.smith.langchain.com"
        assert os.environ["LANGSMITH_API_KEY"] == "lsv2_test_key"
        assert os.environ["LANGSMITH_PROJECT"] == "careercraftAI"


def test_huggingface_embeddings_with_mocked_router():
    from unittest.mock import MagicMock, patch
    from app.rag.processing.embeddings import embed_query, embed_texts

    # Verify both 1D sentence vector and 2D token matrix (mean pooled) normalize cleanly
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = [
        [3.0, 4.0] + [0.0] * 382,
        [[2.0] + [0.0] * 383, [4.0] + [0.0] * 383],
    ]

    mock_client_instance = MagicMock()
    mock_client_instance.post.return_value = mock_resp
    mock_client_cls = MagicMock()
    mock_client_cls.return_value.__enter__.return_value = mock_client_instance

    with patch("app.rag.processing.embeddings._get_hf_token", return_value="hf_test_token"), \
         patch("app.rag.processing.embeddings.httpx.Client", mock_client_cls):
        vecs = embed_texts(["hello", "world"])
        assert len(vecs) == 2
        assert len(vecs[0]) == 384
        assert abs(vecs[0][0] - 0.6) < 1e-6
        assert abs(vecs[0][1] - 0.8) < 1e-6
        assert abs(vecs[1][0] - 1.0) < 1e-6

        mock_resp.json.return_value = [[1.0] + [0.0] * 383]
        qvec = embed_query("agentic ai")
        assert len(qvec) == 384
        assert abs(qvec[0] - 1.0) < 1e-6
