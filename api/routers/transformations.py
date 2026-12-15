from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger

from api.library_access import (
    LibrarySharing,
    creator,
    mark_created,
    one_sharing,
    require_can_create,
    require_delete,
    require_edit,
    require_read,
    visible_with_sharing,
)
from api.models import (
    DefaultPromptResponse,
    DefaultPromptUpdate,
    TransformationCreate,
    TransformationExecuteRequest,
    TransformationExecuteResponse,
    TransformationResponse,
    TransformationUpdate,
)
from api.principal import Principal, get_principal, require_admin, require_writer
from open_notebook.ai.models import Model
from open_notebook.domain.transformation import DefaultPrompts, Transformation
from open_notebook.exceptions import InvalidInputError, OpenNotebookError
from open_notebook.graphs.transformation import graph as transformation_graph

router = APIRouter()


def _transformation_response(
    transformation: Transformation, sharing: Optional[LibrarySharing] = None
) -> TransformationResponse:
    return TransformationResponse(
        id=transformation.id or "",
        name=transformation.name,
        title=transformation.title,
        description=transformation.description,
        prompt=transformation.prompt,
        apply_default=transformation.apply_default,
        model_id=transformation.model_id,
        created=str(transformation.created),
        updated=str(transformation.updated),
        sharing=sharing,
    )


@router.get("/transformations", response_model=List[TransformationResponse])
async def get_transformations(principal: Principal = Depends(get_principal)):
    """The caller's own transformations and those shared with the instance."""
    try:
        transformations = await Transformation.get_all(order_by="name asc")
        sharing = await visible_with_sharing(
            principal, "transformation", [str(t.id) for t in transformations]
        )
        return [
            _transformation_response(transformation, sharing[str(transformation.id)])
            for transformation in transformations
            if str(transformation.id) in sharing
        ]
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error fetching transformations: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error fetching transformations: {str(e)}"
        )


@router.post(
    "/transformations",
    response_model=TransformationResponse,
)
async def create_transformation(
    transformation_data: TransformationCreate,
    principal: Principal = Depends(creator),
):
    """Create a transformation, private to its creator unless published."""
    try:
        require_can_create(principal)
        # Reject unknown model references up front (same check as execute);
        # otherwise an invalid model_id is stored and only fails at run time.
        if transformation_data.model_id:
            model = await Model.get(transformation_data.model_id)
            if not model:
                raise HTTPException(status_code=404, detail="Model not found")

        new_transformation = Transformation(
            name=transformation_data.name,
            title=transformation_data.title,
            description=transformation_data.description,
            prompt=transformation_data.prompt,
            apply_default=transformation_data.apply_default,
            model_id=transformation_data.model_id,
        )
        await new_transformation.save()
        await mark_created(
            str(new_transformation.id), principal, transformation_data.visibility
        )

        return _transformation_response(
            new_transformation,
            await one_sharing(principal, "transformation", str(new_transformation.id)),
        )
    except HTTPException:
        raise
    except InvalidInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error creating transformation: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error creating transformation: {str(e)}"
        )


@router.post(
    "/transformations/execute",
    response_model=TransformationExecuteResponse,
    # Runs a model on text the caller sends: anyone who may change things.
    dependencies=[Depends(require_writer)],
)
async def execute_transformation(
    execute_request: TransformationExecuteRequest,
    principal: Principal = Depends(get_principal),
):
    """Execute a transformation on input text."""
    try:
        # Someone else's private transformation is not there for the caller.
        await require_read(
            principal, "transformation", execute_request.transformation_id
        )
        # Validate transformation exists
        transformation = await Transformation.get(execute_request.transformation_id)
        if not transformation:
            raise HTTPException(status_code=404, detail="Transformation not found")

        model_id = execute_request.model_id or transformation.model_id

        # Validate explicit or transformation-specific model exists.
        # None is allowed so the graph can use the configured transformation default.
        if model_id:
            model = await Model.get(model_id)
            if not model:
                raise HTTPException(status_code=404, detail="Model not found")

        # Execute the transformation.
        # LangGraph accepts a partial state dict at runtime, but its typed
        # overloads require the full state type (langgraph typing limitation).
        result = await transformation_graph.ainvoke(  # type: ignore[call-overload]
            dict(
                input_text=execute_request.input_text,
                transformation=transformation,
            ),
            config=dict(configurable={"model_id": model_id}),
        )

        return TransformationExecuteResponse(
            output=result["output"],
            transformation_id=execute_request.transformation_id,
            model_id=model_id,
        )

    except HTTPException:
        raise
    except OpenNotebookError:
        raise  # Let global exception handlers return proper status codes
    except Exception as e:
        logger.error(f"Error executing transformation: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error executing transformation: {str(e)}"
        )


@router.get("/transformations/default-prompt", response_model=DefaultPromptResponse)
async def get_default_prompt():
    """Get the default transformation prompt."""
    try:
        default_prompts: DefaultPrompts = await DefaultPrompts.get_instance()  # type: ignore[assignment]

        return DefaultPromptResponse(
            transformation_instructions=default_prompts.transformation_instructions
            or ""
        )
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error fetching default prompt: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error fetching default prompt: {str(e)}"
        )


@router.put(
    "/transformations/default-prompt",
    response_model=DefaultPromptResponse,
    dependencies=[Depends(require_admin)],
)
async def update_default_prompt(prompt_update: DefaultPromptUpdate):
    """Update the default transformation prompt."""
    try:
        default_prompts: DefaultPrompts = await DefaultPrompts.get_instance()  # type: ignore[assignment]

        default_prompts.transformation_instructions = (
            prompt_update.transformation_instructions
        )
        await default_prompts.update()

        return DefaultPromptResponse(
            transformation_instructions=default_prompts.transformation_instructions
        )
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error updating default prompt: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error updating default prompt: {str(e)}"
        )


@router.get(
    "/transformations/{transformation_id}", response_model=TransformationResponse
)
async def get_transformation(
    transformation_id: str, principal: Principal = Depends(get_principal)
):
    """Get a specific transformation by ID."""
    try:
        # The id is checked (400 for a malformed one) before who may see it.
        transformation = await Transformation.get(transformation_id)
        if not transformation:
            raise HTTPException(status_code=404, detail="Transformation not found")
        sharing = await one_sharing(principal, "transformation", str(transformation.id))

        return _transformation_response(transformation, sharing)
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error fetching transformation {transformation_id}: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error fetching transformation: {str(e)}"
        )


@router.put(
    "/transformations/{transformation_id}",
    response_model=TransformationResponse,
)
async def update_transformation(
    transformation_id: str,
    transformation_update: TransformationUpdate,
    principal: Principal = Depends(get_principal),
):
    """Update a transformation (its owner; admins for the instance's own)."""
    try:
        await require_edit(principal, "transformation", transformation_id)
        transformation = await Transformation.get(transformation_id)
        if not transformation:
            raise HTTPException(status_code=404, detail="Transformation not found")

        # Update only provided fields
        if transformation_update.name is not None:
            transformation.name = transformation_update.name
        if transformation_update.title is not None:
            transformation.title = transformation_update.title
        # An explicit "" (or null) clears the description; only an absent
        # field leaves it untouched.
        if "description" in transformation_update.model_fields_set:
            transformation.description = transformation_update.description or ""
        if transformation_update.prompt is not None:
            transformation.prompt = transformation_update.prompt
        if transformation_update.apply_default is not None:
            transformation.apply_default = transformation_update.apply_default
        if "model_id" in transformation_update.model_fields_set:
            # Validate a newly supplied model reference (allow clearing to None).
            if transformation_update.model_id:
                model = await Model.get(transformation_update.model_id)
                if not model:
                    raise HTTPException(status_code=404, detail="Model not found")
            transformation.model_id = transformation_update.model_id

        await transformation.save()

        return _transformation_response(
            transformation,
            await one_sharing(principal, "transformation", str(transformation.id)),
        )
    except HTTPException:
        raise
    except InvalidInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error updating transformation {transformation_id}: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error updating transformation: {str(e)}"
        )


@router.delete("/transformations/{transformation_id}")
async def delete_transformation(
    transformation_id: str, principal: Principal = Depends(get_principal)
):
    """Delete a transformation (its owner; admins may remove any)."""
    try:
        await require_delete(principal, "transformation", transformation_id)
        transformation = await Transformation.get(transformation_id)
        if not transformation:
            raise HTTPException(status_code=404, detail="Transformation not found")

        await transformation.delete()

        return {"message": "Transformation deleted successfully"}
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error deleting transformation {transformation_id}: {str(e)}")
        raise HTTPException(
            status_code=500, detail=f"Error deleting transformation: {str(e)}"
        )
