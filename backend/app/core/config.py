"""应用配置。"""

from pathlib import Path

from pydantic import PostgresDsn, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    """运行时配置，来自 .env 与 .env.local。"""

    model_config = SettingsConfigDict(
        env_file=(
            str(PROJECT_DIR / ".env"),
        ),
        env_ignore_empty=True,
        extra="ignore",
    )

    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "Consistency Analyzer"
    FRONTEND_HOST: str = "http://localhost:5173"

    DATABASE_URL: PostgresDsn
    TEST_DATABASE_URL: str | None = None

    LLM_BASE_URL: str = "https://api.deepseek.com"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "deepseek-flash"
    LLM_TIMEOUT: int = 60
    LLM_CONCURRENCY: int = 8
    LLM_MAX_CALLS: int = 800

    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_MODEL: str = "bge-m3"
    EMBEDDING_DIM: int = 1024

    CANDIDATE_K: int = 8

    # 文档解析范围（按 Word 的分页标记估算，页码从 1 开始；结束页 0 表示不限制）
    REQUIREMENT_PAGE_START: int = 1
    REQUIREMENT_PAGE_END: int = 0
    DESIGN_PAGE_START: int = 1
    DESIGN_PAGE_END: int = 0
    # 判定 + 原子化合并为一次调用时，每批候选块数量
    EXTRACT_BATCH_SIZE: int = 6
    # 每个原子参与等价确认的邻居数
    MERGE_CANDIDATE_K: int = 3
    # 是否在解析流水线中执行“相似原子合并”
    ENABLE_ATOM_MERGE: bool = False

    DATA_DIR: Path = BACKEND_DIR / "data"
    SAMPLE_DIR: Path = BACKEND_DIR / "samples"

    SENTRY_DSN: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def llm_enabled(self) -> bool:
        """是否已配置对话模型。"""
        return bool(self.LLM_API_KEY)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def embedding_enabled(self) -> bool:
        """是否已配置向量化服务。"""
        return bool(self.EMBEDDING_BASE_URL)

    @property
    def embedding_url(self) -> str:
        """返回完整的 embeddings 端点，兼容 base URL 与完整 URL。"""
        url = self.EMBEDDING_BASE_URL.rstrip("/")
        if not url:
            return ""
        if url.endswith("/embeddings"):
            return url
        return f"{url}/embeddings"


settings = Settings()  # type: ignore[call-arg]
