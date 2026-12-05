import uvicorn

from .config import Settings


def main() -> None:
    settings = Settings()
    settings.validate()
    # app.py validates the real peer before trusting nginx's identity headers.
    uvicorn.run("opikvm.app:app", host=settings.host, port=settings.port,
                access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
