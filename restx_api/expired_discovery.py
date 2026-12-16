"""HTTP routes for expired F&O discovery (expiry dates + contract symbols)."""

import os

from flask import jsonify, make_response, request
from flask_restx import Namespace, Resource
from marshmallow import ValidationError

from limiter import limiter
from services.expired_discovery_service import get_expired_contracts, get_expiry_dates
from utils.logging import get_logger

from .data_schemas import ExpiredContractsSchema, ExpiryDatesSchema

API_RATE_LIMIT = os.getenv("API_RATE_LIMIT", "10 per second")
api = Namespace(
    "expired-discovery", description="Expired F&O Discovery API (Fyers)"
)

logger = get_logger(__name__)
expiry_dates_schema = ExpiryDatesSchema()
expired_contracts_schema = ExpiredContractsSchema()


@api.route("/expiry-dates", strict_slashes=False)
class ExpiryDates(Resource):
    @limiter.limit(API_RATE_LIMIT)
    def post(self):
        """List expired futures/options expiry dates for one underlying."""
        try:
            data = expiry_dates_schema.load(request.json)
            _success, payload, code = get_expiry_dates(
                symbol=data["symbol"],
                range_from=data["range_from"].isoformat(),
                range_to=data["range_to"].isoformat(),
                api_key=data["apikey"],
            )
            return make_response(jsonify(payload), code)
        except ValidationError as err:
            return make_response(jsonify({"status": "error", "message": err.messages}), 400)
        except Exception as e:
            logger.exception(f"Unexpected error in expiry-dates endpoint: {e}")
            return make_response(
                jsonify({"status": "error", "message": "An unexpected error occurred"}), 500
            )


@api.route("/contracts", strict_slashes=False)
class ExpiredContracts(Resource):
    @limiter.limit(API_RATE_LIMIT)
    def post(self):
        """List exact expired contract symbols for one underlying and expiry."""
        try:
            data = expired_contracts_schema.load(request.json)
            _success, payload, code = get_expired_contracts(
                symbol=data["symbol"],
                expiry_date=data["expiry_date"].isoformat(),
                api_key=data["apikey"],
            )
            return make_response(jsonify(payload), code)
        except ValidationError as err:
            return make_response(jsonify({"status": "error", "message": err.messages}), 400)
        except Exception as e:
            logger.exception(f"Unexpected error in expired-contracts endpoint: {e}")
            return make_response(
                jsonify({"status": "error", "message": "An unexpected error occurred"}), 500
            )
