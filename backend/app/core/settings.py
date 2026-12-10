from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "基地采收放行系统"
    app_env: str = "development"
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173"

    # 日志：目录相对 backend/ 解析；保留天数同时用于文件轮转和后续的日志清理
    log_level: str = "INFO"
    log_dir: str = "./logs"
    log_retention_days: int = 14
    log_console: bool = True
    # 超过该耗时的请求按 WARNING 记录，方便发现慢接口
    log_slow_request_ms: int = 1000
    # 只有部署在 nginx 之后才应打开；否则客户端可伪造 X-Forwarded-For
    trust_proxy_headers: bool = False

    # 用户行为日志：写操作全量入库，GET 只走白名单；队列满或断库时降级到文件
    operation_log_enabled: bool = True
    operation_log_queue_size: int = 5000
    operation_log_flush_size: int = 50
    operation_log_flush_interval: float = 1.0
    operation_log_retention_days: int = 90

    database_url: str = (
        "mysql+pymysql://harvest:replace-me@127.0.0.1:3306/"
        "harvest_release?charset=utf8mb4"
    )
    auto_create_tables: bool = False

    jwt_secret: str = "development-only-change-me"
    jwt_expire_minutes: int = 480
    jwt_algorithm: str = "HS256"

    seed_admin_username: str = "admin"
    seed_admin_password: str = "ChangeMe123!"
    seed_demo_password: str = "ReplaceWithDemoPassword!"
    seed_demo_data: bool = False

    chat_provider: str = "dashscope"
    chat_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    chat_model: str = "qwen3.8-flash"
    chat_api_key_env: str = "DASHSCOPE_API_KEY"

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_embed_model: str = "bge-m3"
    embedding_dimension: int = 1024
    chroma_persist_dir: str = "./data/chroma"
    rag_top_k: int = 5
    rag_candidate_n: int = 20
    rag_min_score: float = 0.30
    rag_max_context_chars: int = 6000
    rag_default_mode: str = "hybrid"
    bm25_rrf_k: int = 60

    # 太和县天气：第一版使用免密钥 Open-Meteo，正式环境可替换供应商实现
    weather_provider: str = "amap"
    taihe_latitude: float = 33.16
    taihe_longitude: float = 115.62
    weather_location_name: str = "安徽省阜阳市太和县"
    weather_city_adcode: str = "341222"
    amap_weather_api_key: str = ""
    weather_cache_minutes: int = 30

    upload_dir: str = "./data/uploads"
    upload_max_mb: int = 10

    agent_max_steps: int = 6
    agent_max_seconds: int = 30
    agent_tool_max_calls: int = 5
    tool_timeout_seconds: int = 8
    # 工具执行隔离：并发线程数、单条 SQL 超时、熔断阈值与恢复时间
    tool_max_workers: int = 4
    tool_sql_timeout_ms: int = 6000
    tool_circuit_threshold: int = 4
    tool_circuit_reset_seconds: int = 30

    # 图片录入：多模态识别模型（DashScope 兼容模式）
    chat_vl_model: str = "qwen-vl-max"

    # MCP：新增工具以 MCP 服务形式部署，Agent 作为 Client 调用
    mcp_enabled: bool = True
    mcp_server_url: str = "http://127.0.0.1:8021/mcp"
    mcp_timeout_seconds: int = 10

    # LangSmith 追踪（未配置时仅保留本地步骤记录）
    langsmith_tracing: bool = False
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_project: str = "harvest-release-agent"
    langsmith_api_key: str = ""
    langsmith_api_key_env: str = "LANGSMITH_API_KEY"

    # Coze / Dify 低代码平台
    dify_enabled: bool = False
    dify_base_url: str = "http://127.0.0.1:8080/v1"
    dify_api_key: str = ""
    dify_api_key_env: str = "DIFY_API_KEY"
    dify_timeout_seconds: int = 30

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    def resolve_path(self, value: str) -> Path:
        path = Path(value)
        if path.is_absolute():
            return path
        return (BACKEND_DIR / path).resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
