"""The { "data": ..., "error": ... } envelope and app-wide error handlers."""

import logging

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from ..services.patients import PatientNotFound
from ..validation import ValidationError

logger = logging.getLogger(__name__)


def success(data, status: int = 200):
    return jsonify({"data": data, "error": None}), status


def failure(status: int, code: str, message: str, fields: dict | None = None):
    error: dict = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return jsonify({"data": None, "error": error}), status


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ValidationError)
    def handle_validation_error(exc: ValidationError):
        return failure(422, "validation_error", "One or more fields are invalid.", exc.fields)

    @app.errorhandler(PatientNotFound)
    def handle_patient_not_found(exc: PatientNotFound):
        return failure(404, "not_found", "Patient not found.")

    @app.errorhandler(HTTPException)
    def handle_http_error(exc: HTTPException):
        if exc.code is None or exc.code < 400:
            return exc  # redirects
        return failure(exc.code, exc.name.lower().replace(" ", "_"), exc.description or exc.name)

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc: Exception):
        logger.exception("Unhandled error")
        return failure(500, "internal_server_error", "Something went wrong on our side.")
