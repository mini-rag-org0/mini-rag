from ..LLMInterface import LLMInterface
from ..LLMEnums import OpenAIEnum
from openai import AsyncOpenAI, RateLimitError
import asyncio
import logging
from typing import List, Union

class OpenAIProvider(LLMInterface):

    def __init__(self, api_key: str, api_url: str=None,
                 default_input_max_characters: int=1000,
                 default_generation_max_output_tokens: int=1000,
                 default_generation_temprature: float=0.1):
        
        self.api_key = api_key
        self.api_url = api_url

        self.default_input_max_characters = default_input_max_characters
        self.default_generation_max_output_tokens = default_generation_max_output_tokens
        self.default_generation_temprature = default_generation_temprature

        self.generation_model_id = None

        self.embedding_model_id = None
        self.embedding_size = None

        self.client = AsyncOpenAI(
            api_key= self.api_key,
            base_url=  self.api_url if self.api_url and len(self.api_url) else None,
            default_headers={"ngrok-skip-browser-warning": "true"},
            # free tiers answer 429 often; the client waits and retries
            max_retries=8
        )

        self.enums = OpenAIEnum

        self.logger = logging.getLogger(__name__)


    def set_generation_model(self, model_id: str):
        self.generation_model_id = model_id


    def set_embedding_model(self, model_id: str, embedding_size:int):
        self.embedding_model_id = model_id
        self.embedding_size = embedding_size


    @staticmethod
    def is_reasoning_model(model_id: str) -> bool:
        m = (model_id or "").lower()
        return m.startswith(("gpt-5", "o1", "o3", "o4"))

    def process_text(self, text: str):
        return text.strip()


    async def generate_text(self, prompt: str,chat_history:list = None, max_output_tokens: int = None,
                      temperature: float = None ):
        
        if chat_history is None:
            chat_history = []
        if not self.client:
            self.logger.error("OpenAI client was not set")
            return None
        
        if not self.generation_model_id:
             self.logger.error("Generation model for OpenAI was not set")
             return None
        
        max_output_tokens = max_output_tokens if max_output_tokens else self.default_generation_max_output_tokens
        # 'is not None' so an explicit temperature of 0 is respected
        temperature = temperature if temperature is not None else self.default_generation_temprature

        messages = chat_history.copy()
        messages.append(
            self.construct_prompt(prompt=prompt, role = OpenAIEnum.USER.value)
        )

        params = {"model": self.generation_model_id, "messages": messages}
        if self.is_reasoning_model(self.generation_model_id):
            # gpt-5.x / o-series: only the default temperature, and a different token parameter
            params["max_completion_tokens"] = max_output_tokens
        else:
            params["max_tokens"] = max_output_tokens
            params["temperature"] = temperature
        response = await self.client.chat.completions.create(**params)

        
        if not response or not response.choices or len(response.choices)==0 or not response.choices[0].message:
            self.logger.error("Error while generating text with OpenAI")
            return None
        
        return response.choices[0].message.content
    

     
    async def embed_text(self, text: Union[str, List[str]], document_type: str = None):
        
        if not self.client:
            self.logger.error("OpenAI client was not set")
            return None
        
        if isinstance(text, str):
            text = [text]

        if not self.embedding_model_id:
            self.logger.error("Embedding model for OpenAI was not set")
            return None
        
        params = {"model": self.embedding_model_id, "input": text}
        # text-embedding-3-* can return fewer dimensions than their default, so the
        # larger, more accurate model still fits the existing 1536-size vector table.
        if self.embedding_model_id.startswith(("text-embedding-3", "gemini-embedding")) and self.embedding_size:
            params["dimensions"] = int(self.embedding_size)
        # Indexing sends batches. On a per-minute token limit, wait for the next
        # minute instead of failing the whole run. A single question fails fast.
        for attempt in range(6):
            try:
                response = await self.client.embeddings.create(**params)
                break
            except RateLimitError:
                if len(text) == 1 or attempt == 5:
                    raise
                self.logger.warning("Embedding rate limit reached, waiting 30s")
                await asyncio.sleep(30)

        if not response or not response.data or len(response.data) == 0 or not response.data[0].embedding:
            self.logger.error("Error while embedding text with OpenAI")
            return None

        return [ rec.embedding for rec in response.data ]
    

    def construct_prompt(self, prompt:str, role: str):
        return{
            "role" : role,
            "content": prompt
        }
        




