"""Application factory."""

import logging
import sys

from flask import Flask, redirect, url_for

from .config import load_config
from .database import init_database


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.update(load_config())
    app.config.update(overrides or {})
    app.json.sort_keys = False  # keep fields in the order of the data model

    logging.basicConfig(
        stream=sys.stdout,
        level=app.config["LOG_LEVEL"],
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # basicConfig does nothing if the host has already set up logging, as Vercel may.
    logging.getLogger().setLevel(app.config["LOG_LEVEL"])
    if not app.config["DATA_ENCRYPTION_KEY"]:
        logging.getLogger(__name__).warning(
            "DATA_ENCRYPTION_KEY is not set: sensitive fields are stored unencrypted"
        )
    init_database(app)

    from .api.patients import bp as patients_bp
    from .api.responses import register_error_handlers, success
    from .dashboard.routes import bp as dashboard_bp
    from .voice.webhook import bp as voice_bp

    app.register_blueprint(patients_bp)
    app.register_blueprint(voice_bp)
    app.register_blueprint(dashboard_bp)
    register_error_handlers(app)

    @app.get("/")
    def index():
        return redirect(url_for("dashboard.patient_list"))

    @app.get("/health")
    def health():
        # Deliberately does not touch the database, so that monitoring this URL
        # doesn't stop Neon from suspending when idle.
        return success({"status": "ok"})

    return app
