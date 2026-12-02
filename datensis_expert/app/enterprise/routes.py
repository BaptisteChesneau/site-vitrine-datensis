"""API routes for the DATENSIS Expert enterprise module."""

from flask import Blueprint, current_app, jsonify, request, session

from app.database import DATABASE_ERRORS

from .services import get_enterprise, save_enterprise
from .validators import EnterpriseValidationError


def create_enterprise_blueprint(
    database,
    role_required,
    require_csrf,
    protect,
    reveal,
):
    """Create and configure the enterprise API blueprint."""

    bp = Blueprint(
        "enterprise",
        __name__,
        url_prefix="/api/enterprise",
    )

    # =====================================================
    # CLIENT - RETRIEVE ENTERPRISE INFORMATION
    # =====================================================

    @bp.get("/client")
    @role_required("client")
    def client_enterprise():
        """Return the authenticated client's enterprise information."""

        db = database()
        user_id = session["user_id"]

        try:
            enterprise = get_enterprise(
                db,
                user_id,
                reveal,
            )

            if enterprise is None:
                return jsonify(
                    success=False,
                    error="Dossier client introuvable.",
                ), 404

            return jsonify(
                success=True,
                enterprise=enterprise,
            )

        except DATABASE_ERRORS:
            db.rollback()

            current_app.logger.exception("Enterprise information retrieval failed.")

            return jsonify(
                success=False,
                error="Impossible de récupérer les informations.",
            ), 500

    # =====================================================
    # CLIENT - UPDATE ENTERPRISE INFORMATION
    # =====================================================

    @bp.post("/client")
    @role_required("client")
    def update_client_enterprise():
        """Update the authenticated client's enterprise information."""

        require_csrf()

        db = database()
        user_id = session["user_id"]

        allowed_fields = {
            "company_name",
            "siret",
            "legal_form",
            "activity",
            "address",
            "postal_code",
            "city",
            "country",
            "ape_code",
            "closing_day",
            "closing_month",
        }

        data = {
            field: request.form[field]
            for field in allowed_fields
            if field in request.form
        }

        if not data:
            return jsonify(
                success=False,
                error="Aucune information à enregistrer.",
            ), 400

        try:
            enterprise = save_enterprise(
                db,
                user_id,
                data,
                protect,
                reveal,
            )

            if enterprise is None:
                return jsonify(
                    success=False,
                    error="Dossier client introuvable.",
                ), 404

            return jsonify(
                success=True,
                message="Informations entreprise enregistrées.",
                enterprise=enterprise,
            )

        except EnterpriseValidationError as exc:
            return jsonify(
                success=False,
                error=str(exc),
            ), 400

        except DATABASE_ERRORS:
            db.rollback()

            current_app.logger.exception("Enterprise information update failed.")

            return jsonify(
                success=False,
                error="Impossible d'enregistrer les informations.",
            ), 500

    # =====================================================
    # CABINET - RETRIEVE CLIENT ENTERPRISE INFORMATION
    # =====================================================

    @bp.get("/cabinet/<int:user_id>")
    @role_required("cabinet")
    def cabinet_enterprise(user_id):
        """Return enterprise information for a selected client."""

        db = database()

        try:
            enterprise = get_enterprise(
                db,
                user_id,
                reveal,
            )

            if enterprise is None:
                return jsonify(
                    success=False,
                    error="Dossier client introuvable.",
                ), 404

            return jsonify(
                success=True,
                user_id=user_id,
                enterprise=enterprise,
            )

        except DATABASE_ERRORS:
            db.rollback()

            current_app.logger.exception(
                "Cabinet enterprise information retrieval failed."
            )

            return jsonify(
                success=False,
                error="Impossible de consulter le dossier.",
            ), 500

    return bp
