from fastapi import APIRouter, Request

router = APIRouter(tags=["review sets"])


@router.get("/review-sets")
async def list_review_sets(request: Request) -> list[dict[str, str]]:
    return getattr(request.app.state, "review_sets", [])
