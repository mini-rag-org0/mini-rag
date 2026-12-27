from ..VectorDBInterface import VectorDBInterface
from ..VectorDBEnums import (DistnaceMethodEnum,PgVectorDistnaceMethodEnum
                             ,PgVectorTableSchemeEnums,PgVectorTableSchemeEnums,PgVectorIndexTypeEnum)
from typing import List
import logging
import re
from models.db_schemes import RetrieveDocument
from sqlalchemy.sql import text as sql_text
import json

class PGVectorProvider(VectorDBInterface):
    def __init__(self, db_client : str, default_vector_size: int = 384,
                    distance_method: str = None, index_threshold : int = 100    ):
        
        self.db_client = db_client
        self.default_vector_size = default_vector_size
        
        self.index_threshold = index_threshold

        if distance_method == DistnaceMethodEnum.COSINE.value:
            distance_method =PgVectorDistnaceMethodEnum.COSINE.value
        elif distance_method == DistnaceMethodEnum.DOT.value:
            distance_method =PgVectorDistnaceMethodEnum.DOT.value
        else:
            # Unknown or missing value: fall back to cosine instead of building invalid SQL
            distance_method = PgVectorDistnaceMethodEnum.COSINE.value

        self.pgvector_table_prefix = PgVectorTableSchemeEnums._PREFIX.value
        self.distance_method = distance_method

        self.logger = logging.getLogger("uvicorn")
        self.default_index_name = lambda collection_name: f"{collection_name}_vector_idx"

    def _validate_identifier(self, name: str) -> str:
        """Validate that a name is a safe SQL identifier to prevent injection."""
        if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', name):
            raise ValueError(f"Invalid SQL identifier: {name}")
        return name

    def _parse_metadata(self, value) -> dict:
        """jsonb comes back from asyncpg as a JSON string; turn it into a dict."""
        if value is None:
            return {}
        if isinstance(value, dict):
            return value
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}

    async def connect(self):
        async with self.db_client() as session:
            try:
                # Check if vector extension already exists
                result = await session.execute(sql_text(
                    "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
                ))
                extension_exists = result.scalar_one_or_none()
                
                if not extension_exists:
                    # Only create if it doesn't exist
                    await session.execute(sql_text("CREATE EXTENSION vector"))
                    await session.commit()
            except Exception as e:
                # If extension already exists or any other error, just log and continue
                self.logger.warning(f"Vector extension setup: {str(e)}")
                await session.rollback()
    
    async def disconnect(self):
        pass

    async def is_collection_existed(self, collection_name: str)->bool :
        
        record = None
        async with self.db_client() as session:
            async with session.begin():
                list_tbl = sql_text(f'SELECT * FROM pg_tables WHERE tablename = :collection_name')
                results = await session.execute(list_tbl, {"collection_name": collection_name})
                record = results.scalar_one_or_none()

        return record is not None
    
    async def list_all_collection(self)->List :
        async with self.db_client() as session:
            async with session.begin():
                list_tbl = sql_text('SELECT tablename FROM pg_tables WHERE tablename LIKE :prefix')
                results = await session.execute(list_tbl,{"prefix":self.pgvector_table_prefix})
                records = results.scalars().all()

        return records
    
    async def get_collection_info(self, collection_name: str)->dict:
        async with self.db_client() as session:
            async with session.begin():
                table_info_sql = sql_text(f'''
                    SELECT schemaname, tablename, tableowner, tablespace, hasindexes 
                    FROM pg_tables 
                    WHERE tablename = :collection_name
                ''')

                self._validate_identifier(collection_name)
                count_sql = sql_text(f'SELECT COUNT(*) FROM {collection_name}')

                table_info = await session.execute(table_info_sql,{"collection_name":collection_name})
                record_count = await session.execute(count_sql)

                table_data = table_info.fetchone()

                if not table_data:
                    return None
                
                return{
                    "table_info": {
                        "schemaname": table_data[0],
                        "tabelname": table_data[1],
                        "tableowner": table_data[2],
                        "tablespace": table_data[3],
                        "hasindexes": table_data[4]
                    },
                    "record_count": record_count.scalar_one(),
                }
            
    async  def delete_collection(self, collection_name:str):
        self._validate_identifier(collection_name)
        async with self.db_client() as session:
            async with session.begin():
                self.logger.info(f"Deleting collection: {collection_name}")

                delete_sql = sql_text(f'DROP TABLE IF EXISTS {collection_name}')
                await session.execute(delete_sql)
                await session.commit()

            return True
    
    async def create_collection(self,collection_name: str,
                          embedding_size: int,
                          do_reset: bool = False):
        if do_reset:
            _ =await self.delete_collection(collection_name=collection_name)

        self._validate_identifier(collection_name)
        is_collection_existed = await self.is_collection_existed(collection_name=collection_name)
        if not is_collection_existed:
            self.logger.info(f"Creating collection: {collection_name}")
            async with self.db_client() as session:
                async with session.begin():
                    create_sql = sql_text(
                        f'CREATE TABLE {collection_name} ('
                            f'{PgVectorTableSchemeEnums.ID.value} bigserial PRIMARY KEY,'
                            f'{PgVectorTableSchemeEnums.TEXT.value} text, '
                            f'{PgVectorTableSchemeEnums.VECTOR.value} vector({embedding_size}), '
                            f'{PgVectorTableSchemeEnums.METADATA.value} jsonb DEFAULT \'{{}}\', '
                            f'{PgVectorTableSchemeEnums.CHUNK_ID.value} integer, '
                            f'FOREIGN KEY ({PgVectorTableSchemeEnums.CHUNK_ID.value}) REFERENCES chunks(chunk_id) ON DELETE CASCADE'
                        ')'
                    )
                    await session.execute(create_sql)
                    await session.commit()
            
                return True

        return False


    async def is_index_existed(self, collection_name: str)-> bool:
        index_name = self.default_index_name(collection_name)
        async with self.db_client() as session:
            async with session.begin():
                check_sql = sql_text(f"""
                                    SELECT 1 
                                    FROM pg_indexes
                                    WHERE tablename = :collection_name
                                    AND indexname = :index_name
                                     """)
                results = await session.execute(check_sql,{
                    "collection_name": collection_name,
                    "index_name": index_name
                })
                return bool(results.scalar_one_or_none())
            

    async def create_vector_index(self, collection_name: str,
                                   index_type: str = PgVectorIndexTypeEnum.HNSW.value):
        self._validate_identifier(collection_name)
        is_index_existed = await self.is_index_existed(collection_name=collection_name)
        if is_index_existed:
            return False
        

        async with self.db_client() as session:
                async with session.begin():
                    count_sql = sql_text(f'SELECT COUNT(*) FROM {collection_name}')
                    result = await session.execute(count_sql)
                    records_count = result.scalar_one()

                    if records_count < self.index_threshold:
                        return False
                    

                    self.logger.info(f"START: Creating vector index for collection {collection_name}")
                    
                    index_name = self.default_index_name(collection_name)
                    create_idx_sql = sql_text(
                                                f"CREATE INDEX {index_name} ON {collection_name} "
                                                f"USING {index_type} ({PgVectorTableSchemeEnums.VECTOR.value} {self.distance_method})"
                                              )
                    await session.execute(create_idx_sql)
                    
                    self.logger.info(f"END: Created vector index for collection {collection_name}")

    async def reset_vector_index(self, collection_name: str, 
                                 index_type: str = PgVectorIndexTypeEnum.HNSW.value):
        self._validate_identifier(collection_name)
        index_name = self.default_index_name(collection_name)
        async with self.db_client() as session:
                async with session.begin():
                    drop_sql = sql_text(f"DROP INDEX IF EXISTS {index_name}")
                    await session.execute(drop_sql)
        
        return await self.create_vector_index(collection_name=collection_name , index_type=index_type)
        


    async def insert_one(self,  collection_name:str, text:str, vector:list,
                   metadata: dict = None,
                   record_id :str = None):
        self._validate_identifier(collection_name)
        is_collection_existed = await self.is_collection_existed(collection_name=collection_name)
        if not is_collection_existed:
            self.logger.error(f"Can not insert new record to non-existed collection: {collection_name}")
            return False
        
        if not record_id:
            self.logger.error(f"Can not insert new record without chunk_id: {collection_name}")
            return False
        metadata_json = json.dumps(metadata, ensure_ascii=False) if metadata else "{}"
        async with self.db_client() as session:
                async with session.begin():
                    insert_sql = sql_text(f'INSERT INTO {collection_name} '
                                      f'({PgVectorTableSchemeEnums.TEXT.value}, {PgVectorTableSchemeEnums.VECTOR.value}, {PgVectorTableSchemeEnums.METADATA.value}, {PgVectorTableSchemeEnums.CHUNK_ID.value}) '
                                      'VALUES (:text, :vector, :metadata, :chunk_id)'
                                      )
                    await session.execute(insert_sql,{
                        "text": text,
                        "vector": "[" +",".join([ str(v) for v in vector]) +"]",
                        "metadata": metadata_json,
                        "chunk_id": record_id
                    })
                    await session.commit()

                    await self.create_vector_index(collection_name=collection_name)

                    

        return True
    

    async def insert_many(self,  collection_name:str, texts:str, 
                   vectors:list,
                   metadata: dict = None,
                   record_ids :str = None, batch_size: int = 50):

        self._validate_identifier(collection_name)
        is_collection_existed = await self.is_collection_existed(collection_name=collection_name)
        if not is_collection_existed:
            self.logger.error(f"Can not insert new records to non-existed collection: {collection_name}")
            return False
        
        if len(vectors) != len(record_ids):
            self.logger.error(f"Invalid data items for collection: {collection_name}")
            return False
        
        if not metadata or len(metadata)==0:
            metadata = [None] * len(texts)

        async with self.db_client() as session:
            async with session.begin():
                for i in range(0, len(texts), batch_size):
                    batch_texts = texts[i:i+batch_size]
                    batch_vectors = vectors[i:i + batch_size]
                    batch_metadata = metadata[i:i + batch_size]
                    batch_record_ids = record_ids[i:i + batch_size]

                    values = []

                    for _text, _vector, _metadata, _record_id in zip(batch_texts, batch_vectors, batch_metadata, batch_record_ids):
                        
                        metadata_json = json.dumps(_metadata, ensure_ascii=False) if _metadata is not None else "{}"
                        values.append({
                            'text': _text,
                            'vector': "[" + ",".join([ str(v) for v in _vector ]) + "]",
                            'metadata': metadata_json,
                            'chunk_id': _record_id
                        })
                    
                    batch_insert_sql = sql_text(f'INSERT INTO {collection_name} '
                                    f'({PgVectorTableSchemeEnums.TEXT.value}, '
                                    f'{PgVectorTableSchemeEnums.VECTOR.value}, '
                                    f'{PgVectorTableSchemeEnums.METADATA.value}, '
                                    f'{PgVectorTableSchemeEnums.CHUNK_ID.value}) '
                                    f'VALUES (:text, :vector, :metadata, :chunk_id)')
                    
                    # indexing without do_reset must not add a second vector per chunk
                    await session.execute(
                        sql_text(f'DELETE FROM {collection_name} '
                                 f'WHERE {PgVectorTableSchemeEnums.CHUNK_ID.value} = ANY(:ids)'),
                        {"ids": list(batch_record_ids)})
                    await session.execute(batch_insert_sql, values)

        await self.create_vector_index(collection_name=collection_name)

        return True
    

    async def search_by_vector(self, collection_name:str, vector:list, limit: int) -> List[RetrieveDocument] :

        self._validate_identifier(collection_name)
        vector = "[" + ",".join([ str(v) for v in vector ]) + "]"

        async with self.db_client() as session:
                async with session.begin():
                    try:
                        # ORDER BY must be the raw distance expression ("vector <op> :q ASC")
                        # for Postgres to use the HNSW index. Ordering by a computed alias
                        # such as "score DESC" forces a full scan of every row.
                        col = PgVectorTableSchemeEnums.VECTOR.value
                        if self.distance_method == PgVectorDistnaceMethodEnum.DOT.value:
                            # <#> returns the NEGATIVE inner product
                            distance_expr = f"({col} <#> CAST(:vector AS vector))"
                            score_expr = f"-{distance_expr}"
                        else:
                            # <=> returns cosine distance (1 - cosine similarity)
                            distance_expr = f"({col} <=> CAST(:vector AS vector))"
                            score_expr = f"1 - {distance_expr}"

                        search_sql = sql_text(f'SELECT {PgVectorTableSchemeEnums.TEXT.value} as text, {score_expr} as score, '
                                          f'{PgVectorTableSchemeEnums.METADATA.value} as metadata'
                                          f' FROM {collection_name}'
                                          f' ORDER BY {distance_expr} ASC '
                                          'LIMIT :limit'
                                          )
                        
                        result = await session.execute(search_sql,{"vector":vector, "limit":limit})

                        records = result.fetchall()

                        return[
                            RetrieveDocument(
                                text= record.text,
                                score = record.score,
                                metadata = self._parse_metadata(record.metadata),
                            )
                            
                            for record in records
                        ]
                    except Exception as e:
                        self.logger.error(f"Error searching collection {collection_name}: {e}")
                        return []