from fastapi import FastAPI, APIRouter, Depends, UploadFile, status , Request, Form
from typing import Optional
from fastapi.responses import JSONResponse
from controllers import DataController,ProcessController,ProjectController,NLPController
from helpers.config import get_setting, Setting
import aiofiles
from models import ResponseSignal
import logging
from .schemes.data import ProccessRequest
from models.ProjectModel import ProjectModel
from models.ChunkModel import ChunkModel
from models.AssetModel import AssetModel
from models.db_schemes import DataChunk, Asset
from models.enums.AssetTypeEnum import AssetTypeEnum

import os


logger = logging.getLogger("uvicorn.error")


data_router = APIRouter(
    prefix
    ="/api/v1/data",
    tags=["api_v1","data"],
)

@data_router.post("/upload/{project_id}")
async def upload_data( request: Request,project_id: int,file: UploadFile,
                      title: Optional[str] = Form(None),
                      app_setting: Setting = Depends(get_setting)):
    """Upload one file. Optional form field "title" (e.g. the law's full Arabic name)
    is stored with the file and written at the top of each of its chunks."""
    

    project_model = await ProjectModel.create_instance(
        db_client= request.app.db_client
    )


    project = await project_model.get_project_or_create_one(
        project_id= project_id
    )

    #validate the file properties
    data_controller = DataController()
    is_valid,result_signal = data_controller.validate_uploaded_file(file= file)

    if not is_valid:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "signal": result_signal
            }
        )
    

    project_dir_path = ProjectController().get_project_path(project_id= project_id)
    file_path, file_id = data_controller.generate_unique_filepath(
        orig_file_name= file.filename,
        project_id=project_id
    )
    try:
        async with aiofiles.open(file_path,"wb") as f:
            while chunk := await file.read(app_setting.FILE_DEFAULT_CHUNK_SIZE):
                await f.write(chunk)
    except Exception as e:
         
         logger.error(f"Error while uploading file: {e}")



         return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "signal": ResponseSignal.FILE_UPOLAD_FAILED.value
            }
        )
    

#store the assets into the database
    asset_model = await AssetModel.create_instance(
        db_client= request.app.db_client
    )

    asser_resource = Asset(
        asset_project_id =project.project_id,
        asset_type = AssetTypeEnum.FILE.value,
        asset_name = file_id,
        asset_size = os.path.getsize(file_path),
        asset_config = {"title": title.strip()} if title and title.strip() else None,
    )

    asset_record =await asset_model.create_asset(asset=asser_resource)


    return JSONResponse(
            content={
                "signal": ResponseSignal.FILE_UPOLAD_SUCCESS.value,
                "file_id": str( asset_record.asset_id),
            }
        )
    
@data_router.post("/process/{project_id}")
async def process_endpoint(project_id: int, process_request: ProccessRequest,
                           request: Request):

    chunk_size = process_request.chunk_size
    overlap_size = process_request.overlap_size
    do_reset= process_request.do_reset

    project_model = await ProjectModel.create_instance(
        db_client= request.app.db_client
        )


    project = await project_model.get_project_or_create_one(
            project_id= project_id
        )
    
    nlp_controller = NLPController(
        vectordb_client = request.app.vectordb_client,
        generation_client = request.app.generation_client,
        embedding_client = request.app.embedding_client,
        template_parser = request.app.template_parser
    )

    asset_model = await AssetModel.create_instance(
            db_client= request.app.db_client
        )

    project_files_ids = {}
    if process_request.file_id:
        asset_record = await asset_model.get_asset_record(
             asset_project_id= project.project_id,
             asset_name= process_request.file_id
        )

        # /upload answers with the numeric asset_id, so accept that too
        if asset_record is None and process_request.file_id.isdigit():
            candidate = await asset_model.get_asset_by_id(asset_id=int(process_request.file_id))
            if candidate is not None and candidate.asset_project_id == project.project_id:
                asset_record = candidate

        if asset_record is None:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={ 
                    "signal": ResponseSignal.FILE_ID_ERROR.value,
                }
            )



        project_files_ids = {
            asset_record.asset_id : (asset_record.asset_name, (asset_record.asset_config or {}).get("title"))
        }
    else:
            project_files = await asset_model.get_all_project_assets(
                asset_project_id=project.project_id,
                asset_type=AssetTypeEnum.FILE.value
            )


            project_files_ids = {
            record.asset_id: (record.asset_name, (record.asset_config or {}).get("title"))
            for record in project_files
        }

    
    if len(project_files_ids)== 0 :
            return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={ 
                "signal": ResponseSignal.NO_FILES_ERROR.value,
            }
        )
         

    process_controller = ProcessController(project_id=project_id)
    
    no_records = 0
    no_files=0
    failed_files = []

    chunk_model=await ChunkModel.create_instance(
            db_client=request.app.db_client
        )


    # Reset the whole project only when the whole project is processed. With a
    # file_id, only that file's chunks are replaced (below), never the others.
    if do_reset ==1 and not process_request.file_id:
            #delete associated vectors collection
            collection_name = nlp_controller.create_collection_name(project_id=project.project_id)
            _ = await request.app.vectordb_client.delete_collection(collection_name=collection_name)

            #delete associated chunks
            _ = await chunk_model.delete_chunks_by_project_id(
                project_id= project.project_id
            )



    for asset_id, (file_id, file_title) in project_files_ids.items():

        file_content = await process_controller.get_file_content(file_id=file_id)

        if file_content is None:
            logger.error(f"Error while processing file: {file_id}")
            failed_files.append(file_id)
            continue

        file_chunks = process_controller.process_file_content(
            file_content= file_content,
            file_id=file_id,
            chunk_size=chunk_size,
            overlap_size=overlap_size,
            title=file_title,
        )

        if file_chunks is None or len(file_chunks) == 0:
            # e.g. a scanned PDF with no text layer. Skip it instead of aborting
            # the whole batch halfway through (earlier files were already saved).
            logger.warning(f"No chunks produced for file: {file_id}")
            failed_files.append(file_id)
            continue

        file_chunks_records=[
            DataChunk(
                chunk_text=chunk.page_content,
                chunk_metadata=chunk.metadata ,
                chunk_order= i+1 ,
                chunk_project_id=project.project_id,
                chunk_asset_id=asset_id
            )

            for i, chunk in enumerate(file_chunks)

        ]

        # Replace this file's earlier chunks (their vectors go with them), so
        # processing a file again never stores it twice. Done only after the new
        # chunks were produced, so a failed file keeps what it had.
        await chunk_model.delete_chunks_by_asset_id(asset_id=asset_id)

        no_records +=await chunk_model.insert_many_chunks(chunks= file_chunks_records)
        no_files +=1


    return JSONResponse(
        content={
            "signal": ResponseSignal.PROCESSING_SUCCESS.value,
            "inserted_chunks": no_records,
            "processed_files":no_files,
            "failed_files": failed_files,

        }
    )
     

@data_router.get("/files/{project_id}")
async def list_files(request: Request, project_id: int):
    """List the files uploaded to a project, with how many chunks each one has.

    chunks == 0 means the file was uploaded but not processed yet.
    """
    asset_model = await AssetModel.create_instance(db_client=request.app.db_client)
    rows = await asset_model.get_project_assets_with_chunk_counts(asset_project_id=project_id)

    process_controller = ProcessController(project_id=project_id)
    files = [
        {
            "asset_id": asset.asset_id,
            "file_name": process_controller.get_display_file_name(asset.asset_name),
            "title": (asset.asset_config or {}).get("title"),
            "stored_name": asset.asset_name,
            "size_kb": round(asset.asset_size / 1024, 1),
            "chunks": chunks,
        }
        for asset, chunks in rows
    ]

    return JSONResponse(
        content={
            "project_id": project_id,
            "files_count": len(files),
            "total_chunks": sum(f["chunks"] for f in files),
            "files": files,
        }
    )


@data_router.delete("/delete/{project_id}")
async def delete_data(request: Request, project_id: int, asset_id: int = None):
    """
    حذف البيانات من المشروع:
    - إذا تم تمرير asset_id: يحذف ملف واحد فقط مع تقطيعاته
    - إذا لم يتم تمرير asset_id: يحذف كل ملفات المشروع مع تقطيعاتها
    """

    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )

    project = await project_model.get_project_or_create_one(
        project_id=project_id
    )

    if project is None:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"signal": "PROJECT_NOT_FOUND"}
        )

    asset_model = await AssetModel.create_instance(
        db_client=request.app.db_client
    )

    chunk_model = await ChunkModel.create_instance(
        db_client=request.app.db_client
    )

    nlp_controller = NLPController(
        vectordb_client=request.app.vectordb_client,
        generation_client=request.app.generation_client,
        embedding_client=request.app.embedding_client,
        template_parser=request.app.template_parser
    )

    project_controller = ProjectController()
    deleted_chunks = 0
    deleted_assets = 0
    deleted_files = []

    if asset_id:
        # === حذف ملف واحد ===
        asset_record = await asset_model.get_asset_by_id(asset_id=asset_id)

        if asset_record is None or asset_record.asset_project_id != project.project_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"signal": "ASSET_NOT_FOUND"}
            )

        # 1. حذف التقطيعات من قاعدة البيانات
        deleted_chunks = await chunk_model.delete_chunks_by_asset_id(asset_id=asset_id)

        # 2. حذف سجل الملف من جدول assets
        await asset_model.delete_asset_by_id(asset_id=asset_id)
        deleted_assets = 1

        # 3. حذف الملف الفعلي من الهارد ديسك
        file_path = os.path.join(
            project_controller.get_project_path(project_id=project_id),
            asset_record.asset_name
        )
        if os.path.exists(file_path):
            os.remove(file_path)
            deleted_files.append(asset_record.asset_name)

        logger.info(f"Deleted asset {asset_id}: {asset_record.asset_name}, chunks: {deleted_chunks}")

    else:
        # === حذف كل ملفات المشروع ===

        # 1. جلب كل الملفات لحذفها من الهارد ديسك
        project_assets = await asset_model.get_all_project_assets(
            asset_project_id=project.project_id,
            asset_type=AssetTypeEnum.FILE.value
        )

        for asset in project_assets:
            file_path = os.path.join(
                project_controller.get_project_path(project_id=project_id),
                asset.asset_name
            )
            if os.path.exists(file_path):
                os.remove(file_path)
                deleted_files.append(asset.asset_name)

        # 2. حذف الـ VectorDB collection (يجب حذفه أولاً لتجنب خطأ الـ Foreign Key)
        collection_name = nlp_controller.create_collection_name(project_id=project.project_id)
        _ = await request.app.vectordb_client.delete_collection(collection_name=collection_name)

        # 3. حذف كل التقطيعات من قاعدة البيانات
        deleted_chunks = await chunk_model.delete_chunks_by_project_id(
            project_id=project.project_id
        )

        # 4. حذف كل سجلات الملفات من جدول assets
        deleted_assets = await asset_model.delete_all_project_assets(
            asset_project_id=project.project_id
        )

        logger.info(f"Deleted ALL data for project {project_id}: assets={deleted_assets}, chunks={deleted_chunks}")

    return JSONResponse(
        content={
            "signal": "DELETE_SUCCESS",
            "deleted_assets": deleted_assets,
            "deleted_chunks": deleted_chunks,
            "deleted_files": deleted_files
        }
    )



