from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from market_pulse_agents.api.routes import create_router
from market_pulse_agents.config.settings import Settings
from market_pulse_agents.workflows.premarket_workflow import create_default_workflow


def create_app(
    use_live_sources: bool | None = None,
    *,
    workflow=None,
) -> FastAPI:
    settings = Settings.from_env()
    live_sources = settings.use_live_sources if use_live_sources is None else use_live_sources
    workflow = workflow or create_default_workflow(use_live_sources=live_sources)
    app = FastAPI(title=settings.app_name)
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^http://(localhost|127\.0\.0\.1):\d+$",
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(create_router(workflow, settings=settings))
    _mount_web_app(app)
    return app

def _mount_web_app(app: FastAPI) -> None:
    web_dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    index_html = web_dist / "index.html"
    assets_dir = web_dist / "assets"
    if not index_html.exists():
        return
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/", include_in_schema=False)
    async def web_index() -> FileResponse:
        return FileResponse(index_html)

    @app.get("/{path:path}", include_in_schema=False)
    async def web_fallback(path: str) -> FileResponse:
        if path.startswith("api/") or path == "health":
            raise HTTPException(status_code=404, detail="Not found")
        file_path = web_dist / path
        if file_path.is_file():
            return FileResponse(file_path)
        return FileResponse(index_html)


app = create_app()
