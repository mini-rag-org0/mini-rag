from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List, Optional
from functools import lru_cache

class Setting(BaseSettings):

    APP_NAME : str
    APP_VERSION : str

    # Security
    API_KEY : Optional[str] = None        # required in the X-API-Key header for data/nlp routes
    ENABLE_DOCS : bool = False  # expose /docs, /redoc, /openapi.json (set True only locally)

    FILE_ALLOWED_TYPE: list
    FILE_MAX_SIZE: int
    FILE_DEFAULT_CHUNK_SIZE : int

    #MONGO_URL:  str
    #MONGODB_DATABASE : str

    POSTGRES_USERNAME: str
    POSTGRES_PASSWORD : str
    POSTGRES_HOST : str
    POSTGRES_PORT : int
    POSTGRES_MAIN_DATABASE : str 

    # Old misspelled name GENERATION_BACEND is still accepted so existing .env files keep working.
    GENERATION_BACKEND : str = Field(validation_alias=AliasChoices("GENERATION_BACKEND", "GENERATION_BACEND"))
    EMBEDDING_BACKEND : str  


    OPENAI_API_KEY : Optional[str] = None
    OPENAI_API_URL : Optional[str] = None
    COHERE_API_KEY : Optional[str] = None

    GENERATION_MODEL_ID_LITERAL: Optional[List[str]] = None
    GENERATION_MODEL_ID : Optional[str] = None
    EMBEDDING_MODEL_ID : Optional[str] = None
    EMBEDDING_SIZE : Optional[int] = None
    INPUT_DEFAULT_MAX_CHARACTERS : Optional[int] = None
    GENERATION_DEFAULT_MAX_TOKENS : Optional[int] = None
    GENERATION_DEFAULT_TEMPERATURE: Optional[float] = None

    VECTOR_DB_BACKEND_LITERAL: Optional[List[str]] = None
    VECTOR_DB_BACKEND :str 
    VECTOR_DB_PATH :str
    # cosine or dot. Without a value the pgvector index SQL was invalid.
    VECTOR_DB_DISTANCE_METHOD : str = Field(default="cosine", validation_alias=AliasChoices("VECTOR_DB_DISTANCE_METHOD", "VECTOR_DB_METHOD"))
    VECTOR_DB_PGVEC_INDEX_THRESHOLD : int = 100

    DEFAULT_LANG : str = "en"
    PRIMARY_LANG : str = "en"

    ARABIC_DIALECT : Optional[str] = None  # e.g. "كويتية", "أردنية", "مصرية"


    # WhatsApp Cloud API Settings
    WHATSAPP_VERIFY_TOKEN: Optional[str] = None
    WHATSAPP_API_TOKEN: Optional[str] = None
    WHATSAPP_PHONE_NUMBER_ID: Optional[str] = None
    WHATSAPP_DEFAULT_PROJECT_ID: Optional[str] = None
    WHATSAPP_APP_SECRET: Optional[str] = None  # Meta App Secret, used to verify webhook signatures
    WHATSAPP_SHOW_SOURCES: bool = False  # append file/page sources to WhatsApp replies

    # extra="ignore": the image also carries src/.env, and an old or renamed key there
    # must not stop the app from starting.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache()
def get_setting():
    return Setting()

