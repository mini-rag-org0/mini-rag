from .BaseDataModel import BaseDataModel
from .db_schemes import Asset, DataChunk
from .enums.DataBaseEnum import DataBaseEnum
from sqlalchemy.future import select
from sqlalchemy import delete, func

class AssetModel(BaseDataModel):

    def __init__(self, db_client: object):
        super().__init__(db_client=db_client)
        self.db_client = db_client

    @classmethod
    async def create_instance(cls, db_client: object):
        instance = cls(db_client)
        return instance

    async def create_asset(self, asset: Asset):

        async with self.db_client() as session:
            async with session.begin():
                session.add(asset)
            await session.commit()
            await session.refresh(asset)
        return asset

    async def get_all_project_assets(self, asset_project_id: str, asset_type: str):

        async with self.db_client() as session:
            stmt = select(Asset).where(
                Asset.asset_project_id == asset_project_id,
                Asset.asset_type == asset_type
            )
            result = await session.execute(stmt)
            records = result.scalars().all()
        return records

    async def get_asset_record(self, asset_project_id: str, asset_name: str):

        async with self.db_client() as session:
            stmt = select(Asset).where(
                Asset.asset_project_id == asset_project_id,
                Asset.asset_name == asset_name
            )
            result = await session.execute(stmt)
            record = result.scalar_one_or_none()
        return record

    async def get_asset_by_id(self, asset_id: int):
        """جلب asset واحد بالـ ID"""
        async with self.db_client() as session:
            stmt = select(Asset).where(Asset.asset_id == asset_id)
            result = await session.execute(stmt)
            record = result.scalar_one_or_none()
        return record

    async def delete_asset_by_id(self, asset_id: int):
        """حذف asset واحد بالـ ID"""
        async with self.db_client() as session:
            async with session.begin():
                stmt = delete(Asset).where(Asset.asset_id == asset_id)
                result = await session.execute(stmt)
            await session.commit()
        return result.rowcount

    async def delete_all_project_assets(self, asset_project_id: int):
        """حذف كل الـ assets الخاصة بمشروع معين"""
        async with self.db_client() as session:
            async with session.begin():
                stmt = delete(Asset).where(Asset.asset_project_id == asset_project_id)
                result = await session.execute(stmt)
            await session.commit()
        return result.rowcount

    async def get_project_assets_with_chunk_counts(self, asset_project_id: int):
        """Return [(asset, chunk_count), ...] for a project, oldest first."""
        async with self.db_client() as session:
            stmt = (
                select(Asset, func.count(DataChunk.chunk_id))
                .outerjoin(DataChunk, DataChunk.chunk_asset_id == Asset.asset_id)
                .where(Asset.asset_project_id == asset_project_id)
                .group_by(Asset.asset_id)
                .order_by(Asset.asset_id)
            )
            result = await session.execute(stmt)
            return [(row[0], row[1]) for row in result.all()]
