import os

from flask import jsonify, make_response, request
from flask_restx import Namespace, Resource
from marshmallow import ValidationError

from limiter import limiter
from services.expired_history_service import get_expired_history
from utils.logging import get_logger

from .data_schemas import ExpiredHistorySchema

API_RATE_LIMIT = os.getenv("API_RATE_LIMIT", "10 per second")
api = Namespace("expired-history", description="Expired F&O Historical Data API")

logger = get_logger(__name__)
expired_history_schema = ExpiredHistorySchema()


@api.route("/", strict_slashes=False)
class ExpiredHistory(Resource):
    @limiter.limit(API_RATE_LIMIT)
    def post(self):
        """Get candles (with optional OI/Greeks) for one expired F&O contract."""
        try:
            data = expired_history_schema.load(request.json)
            if data["end_date"] < data["start_date"]:
                return make_response(
                    jsonify({"status": "error", "message": "end_date is before start_date"}), 400
                )
            _success, response_data, status_code = get_expired_history(
                broker_symbol=data["symbol"],
                resolution=data["resolution"],
                start_date=data["start_date"].isoformat(),
                end_date=data["end_date"].isoformat(),
                include_oi=data["include_oi"],
                include_greeks=data["include_greeks"],
                api_key=data["apikey"],
            )
            return make_response(jsonify(response_data), status_code)
        except ValidationError as err:
            return make_response(jsonify({"status": "error", "message": err.messages}), 400)
        except Exception as e:
            logger.exception(f"Unexpected error in expired-history endpoint: {e}")
            return make_response(
                jsonify({"status": "error", "message": "An unexpected error occurred"}), 500
            )
