from backend.config import get_settings
import uvicorn

if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run("backend.main:app", host=settings.icfcma_host, port=settings.icfcma_port, reload=False)
