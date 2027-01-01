"""Entry point. Vercel serves the `app` object; run `python wsgi.py` locally."""

from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402  (.env must be loaded first)

app = create_app()

if __name__ == "__main__":
    app.run(port=5000, debug=True)
