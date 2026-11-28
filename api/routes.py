from flask import Blueprint, jsonify, request, session

from models import User

from services.predictions import (
    predict_recommendation,
    predict_salary,
    predict_expense,
    predict_cost,
    predict_inflation,
)

from services.preprocessing import PreprocessingError

from services.finance_service import (
    totals,
    category_breakdown,
    user_transactions,
)

from services.ai_assistant import assistant

import logging

logger = logging.getLogger(__name__)

api_bp = Blueprint(
    "api",
    __name__,
    url_prefix="/api",
)


# =========================================================
# PREDICTION HANDLER
# =========================================================

def handle_prediction(func):

    try:

        if not request.is_json:
            return jsonify({
                "error": "Request must be JSON."
            }), 400

        payload = request.get_json()

        if payload is None:
            return jsonify({
                "error": "Empty request body."
            }), 400

        result = func(payload)

        return jsonify(result), 200

    except PreprocessingError as e:

        return jsonify({
            "error": str(e)
        }), 400

    except Exception:

        logger.exception("Prediction endpoint failed")

        return jsonify({
            "error": "An error occurred while processing the prediction."
        }), 500


# =========================================================
# USER FINANCIAL CONTEXT
# =========================================================

def build_user_context(user):

    stats = totals(user)

    categories = category_breakdown(user)

    recent = user_transactions(user)[:5]

    top_categories = ""

    for name, amount in sorted(
        categories.items(),
        key=lambda x: x[1],
        reverse=True
    )[:5]:

        top_categories += f"- {name}: ${amount}\n"

    recent_transactions = ""

    for tx in recent:

        recent_transactions += (
            f"- {tx.date} | "
            f"{tx.category} | "
            f"{tx.type} | "
            f"${tx.amount}\n"
        )

    context = f"""
User Profile

Name: {user.name}
Age: {user.age}
Country: {user.country}
Occupation: {user.occupation_level}
Current Salary: ${user.salary}

Financial Summary

Income: ${stats['income']}
Expenses: ${stats['expenses']}
Balance: ${stats['balance']}
Savings: ${stats['savings']}

Top Expense Categories

{top_categories}

Recent Transactions

{recent_transactions}
"""

    return context


# =========================================================
# AUTHENTICATION HELPER
# =========================================================

def get_authenticated_user():

    user_id = session.get("user_id")

    if not user_id:
        return None

    return User.query.get(user_id)


# =========================================================
# PREDICTION ROUTES
# =========================================================

@api_bp.post("/predict-salary")
def predict_salary_endpoint():

    return handle_prediction(predict_salary)


@api_bp.post("/predict-expense")
def predict_expense_endpoint():

    return handle_prediction(predict_expense)


@api_bp.post("/predict-cost-living")
def predict_cost_endpoint():

    return handle_prediction(predict_cost)


@api_bp.post("/predict-inflation")
def predict_inflation_endpoint():

    return handle_prediction(predict_inflation)


@api_bp.post("/recommendation")
def predict_recommendation_endpoint():

    return handle_prediction(predict_recommendation)


# =========================================================
# AI CHAT
# =========================================================

@api_bp.post("/chat")
def chat_endpoint():

    try:

        # -------------------------------------------------
        # Validate request
        # -------------------------------------------------

        if not request.is_json:
            return jsonify({
                "error": "Request must be JSON."
            }), 400

        payload = request.get_json()

        if not payload:
            return jsonify({
                "error": "Empty request body."
            }), 400

        message = payload.get("message", "").strip()

        if not message:
            return jsonify({
                "error": "Message is required."
            }), 400

        # -------------------------------------------------
        # Authentication
        # -------------------------------------------------

        user = get_authenticated_user()

        if not user:
            return jsonify({
                "error": "Unauthorized"
            }), 401

        user_id = str(user.id)

        # -------------------------------------------------
        # Conversation ID
        # -------------------------------------------------

        conversation_id = payload.get("conversation_id")

        if conversation_id is not None:

            try:
                conversation_id = int(conversation_id)

            except (ValueError, TypeError):

                return jsonify({
                    "error": "Invalid conversation_id."
                }), 400

        # -------------------------------------------------
        # Financial context
        # -------------------------------------------------

        context = build_user_context(user)

        # -------------------------------------------------
        # AI response
        # -------------------------------------------------

        reply = assistant.chat(
            user_message=message,
            user_id=user_id,
            conversation_id=conversation_id,
            context=context,
        )

        # The assistant creates a conversation if no ID
        # was supplied.
        new_conversation_id = assistant.last_conversation_id

        return jsonify({

            "reply": reply,

            "conversation_id": new_conversation_id,

        }), 200

    except PermissionError:

        return jsonify({
            "error": "Conversation not found or access denied."
        }), 404

    except Exception:

        logger.exception("Chat endpoint failed")

        return jsonify({
            "error": "An error occurred while processing your message."
        }), 500


# =========================================================
# CONVERSATION MANAGEMENT
# =========================================================

@api_bp.get("/chat/conversations")
def get_conversations_endpoint():

    try:

        user = get_authenticated_user()

        if not user:
            return jsonify({
                "error": "Unauthorized"
            }), 401

        conversations = assistant.get_user_conversations(
            str(user.id)
        )

        return jsonify({
            "conversations": conversations
        }), 200

    except Exception:

        logger.exception("Failed to load conversations")

        return jsonify({
            "error": "Unable to load conversations."
        }), 500


# ---------------------------------------------------------
# GET CONVERSATION HISTORY
# ---------------------------------------------------------

@api_bp.get("/chat/conversations/<int:conversation_id>")
def get_conversation_endpoint(conversation_id):

    try:

        user = get_authenticated_user()

        if not user:
            return jsonify({
                "error": "Unauthorized"
            }), 401

        messages = assistant.get_conversation_history(
            conversation_id=conversation_id,
            user_id=str(user.id),
        )

        return jsonify({
            "conversation_id": conversation_id,
            "messages": messages
        }), 200

    except PermissionError:

        return jsonify({
            "error": "Conversation not found or access denied."
        }), 404

    except Exception:

        logger.exception("Failed to load conversation")

        return jsonify({
            "error": "Unable to load conversation."
        }), 500


# ---------------------------------------------------------
# DELETE CONVERSATION
# ---------------------------------------------------------

@api_bp.delete("/chat/conversations/<int:conversation_id>")
def delete_conversation_endpoint(conversation_id):

    try:

        user = get_authenticated_user()

        if not user:
            return jsonify({
                "error": "Unauthorized"
            }), 401

        # Verify ownership before deletion.
        if not assistant.db.conversation_belongs_to_user(
            conversation_id,
            str(user.id),
        ):

            return jsonify({
                "error": "Conversation not found."
            }), 404

        assistant.delete_conversation(
            conversation_id=conversation_id,
            user_id=str(user.id),
        )

        return jsonify({
            "message": "Conversation deleted successfully."
        }), 200

    except Exception:

        logger.exception("Failed to delete conversation")

        return jsonify({
            "error": "Unable to delete conversation."
        }), 500


# =========================================================
# LONG-TERM MEMORY MANAGEMENT
# =========================================================

# ---------------------------------------------------------
# GET USER MEMORIES
# ---------------------------------------------------------

@api_bp.get("/chat/memories")
def get_memories_endpoint():

    try:

        user = get_authenticated_user()

        if not user:
            return jsonify({
                "error": "Unauthorized"
            }), 401

        memories = assistant.get_user_memories(
            str(user.id)
        )

        return jsonify({
            "memories": memories
        }), 200

    except Exception:

        logger.exception("Failed to load user memories")

        return jsonify({
            "error": "Unable to load memories."
        }), 500


# ---------------------------------------------------------
# DELETE ONE MEMORY
# ---------------------------------------------------------

@api_bp.delete("/chat/memories/<int:memory_id>")
def delete_memory_endpoint(memory_id):

    try:

        user = get_authenticated_user()

        if not user:
            return jsonify({
                "error": "Unauthorized"
            }), 401

        # Verify ownership.
        memories = assistant.get_user_memories(
            str(user.id)
        )

        memory_exists = any(
            memory["id"] == memory_id
            for memory in memories
        )

        if not memory_exists:

            return jsonify({
                "error": "Memory not found."
            }), 404

        assistant.delete_memory(
            memory_id=memory_id,
            user_id=str(user.id),
        )

        return jsonify({
            "message": "Memory deleted successfully."
        }), 200

    except Exception:

        logger.exception("Failed to delete memory")

        return jsonify({
            "error": "Unable to delete memory."
        }), 500


# ---------------------------------------------------------
# CLEAR ALL USER MEMORIES
# ---------------------------------------------------------

@api_bp.delete("/chat/memories")
def clear_memories_endpoint():

    try:

        user = get_authenticated_user()

        if not user:
            return jsonify({
                "error": "Unauthorized"
            }), 401

        assistant.clear_user_memories(
            str(user.id)
        )

        return jsonify({
            "message": "Memories cleared successfully."
        }), 200

    except Exception:

        logger.exception("Failed to clear memories")

        return jsonify({
            "error": "Unable to clear memories."
        }), 500