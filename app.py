# ============================================================================
# Filename: app.py
# Description: Python Flask Backend Server & REST API for ExpenseIQ
# ============================================================================

import csv
import io
from datetime import datetime
from flask import Flask, render_template, request, jsonify, session, Response
from werkzeug.security import generate_password_hash, check_password_hash
import mysql.connector
from mysql.connector import Error
from ml_predictor import detect_expense_anomaly, predict_next_month_expense

app = Flask(__name__, template_folder='.')
app.secret_key = 'expenseiq_production_secret_key_change_me'

# Database Configuration
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': 'Krishna@123',
    'database': 'expenseiq_db'
}


def get_db_connection():
    """Creates and returns a MySQL database connection."""
    return mysql.connector.connect(**DB_CONFIG)


# ----------------------------------------------------------------------------
# FRONTEND ENTRY ROUTE
# ----------------------------------------------------------------------------
@app.route('/')
def index():
    return render_template('index.html')


# ----------------------------------------------------------------------------
# MODULE 1: USER REGISTRATION & AUTHENTICATION
# ----------------------------------------------------------------------------
@app.route('/api/register', methods=['POST'])
def register():
    data = request.get_json()
    full_name = data.get('full_name', '').strip()
    email = data.get('email', '').strip().lower()
    password = data.get('password', '')

    if not full_name or not email or len(password) < 6:
        return jsonify({'success': False, 'message': 'Invalid input. Password must be at least 6 characters.'}), 400

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT user_id FROM users WHERE email = %s", (email,))
        if cursor.fetchone():
            return jsonify({'success': False, 'message': 'Email already registered.'}), 409

        pw_hash = generate_password_hash(password)
        cursor.execute(
            "INSERT INTO users (full_name, email, password_hash) VALUES (%s, %s, %s)",
            (full_name, email, pw_hash)
        )
        conn.commit()
        session['user_id'] = cursor.lastrowid
        session['full_name'] = full_name

        return jsonify({'success': True, 'user': {'full_name': full_name, 'email': email}})
    except Error as e:
        return jsonify({'success': False, 'message': str(e)}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    email = data.get('email', '').strip().lower()
    password = data.get('password', '')

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
        user = cursor.fetchone()

        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['user_id']
            session['full_name'] = user['full_name']
            return jsonify({'success': True, 'user': {'full_name': user['full_name'], 'email': user['email']}})

        return jsonify({'success': False, 'message': 'Invalid email or password.'}), 401
    except Error as e:
        return jsonify({'success': False, 'message': str(e)}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'success': True})


@app.route('/api/session', methods=['GET'])
def check_session():
    if 'user_id' in session:
        return jsonify({'authenticated': True, 'full_name': session['full_name']})
    return jsonify({'authenticated': False})


# ----------------------------------------------------------------------------
# MODULE 2 & 3: CATEGORIES & TRANSACTIONS (WITH Z-SCORE ANOMALY CHECK)
# ----------------------------------------------------------------------------
@app.route('/api/categories', methods=['GET', 'POST'])
def manage_categories():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user_id = session['user_id']

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        data = request.get_json()
        name = data.get('category_name', '').strip()
        cat_type = data.get('type', 'Expense')
        if not name:
            return jsonify({'success': False, 'message': 'Category name required'}), 400
        cursor.execute(
            "INSERT INTO categories (user_id, category_name, type) VALUES (%s, %s, %s)",
            (user_id, name, cat_type)
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'success': True})

    cursor.execute(
        "SELECT * FROM categories WHERE user_id IS NULL OR user_id = %s ORDER BY type, category_name",
        (user_id,)
    )
    cats = cursor.fetchall()
    cursor.close()
    conn.close()
    return jsonify(cats)


@app.route('/api/transactions', methods=['GET', 'POST'])
def manage_transactions():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user_id = session['user_id']

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        data = request.get_json()
        category_id = int(data['category_id'])
        amount = float(data['amount'])
        trans_type = data['trans_type']
        trans_date = data['trans_date']
        description = data.get('description', '').strip()

        is_anomaly = False
        if trans_type == 'Expense':
            cursor.execute(
                "SELECT amount FROM transactions WHERE user_id = %s AND category_id = %s AND trans_type = 'Expense'",
                (user_id, category_id)
            )
            past_amounts = [float(r['amount']) for r in cursor.fetchall()]
            is_anomaly = detect_expense_anomaly(past_amounts, amount)

        cursor.execute("""
            INSERT INTO transactions (user_id, category_id, amount, trans_type, trans_date, description, is_anomaly)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (user_id, category_id, amount, trans_type, trans_date, description, is_anomaly))
        conn.commit()

        # Check Budget Threshold Alert
        month_year = trans_date[:7]
        budget_alert = None
        if trans_type == 'Expense':
            cursor.execute(
                "SELECT limit_amount FROM budgets WHERE user_id = %s AND category_id = %s AND month_year = %s",
                (user_id, category_id, month_year)
            )
            budget = cursor.fetchone()
            if budget:
                cursor.execute("""
                    SELECT SUM(amount) AS spent FROM transactions
                    WHERE user_id = %s AND category_id = %s AND trans_type = 'Expense'
                    AND DATE_FORMAT(trans_date, '%Y-%m') = %s
                """, (user_id, category_id, month_year))
                spent = float(cursor.fetchone()['spent'] or 0)
                limit_amt = float(budget['limit_amount'])
                pct = (spent / limit_amt) * 100
                if pct >= 100:
                    budget_alert = f"EXCEEDED: You have spent {pct:.0f}% of your monthly budget for this category!"
                elif pct >= 80:
                    budget_alert = f"WARNING: You have reached {pct:.0f}% of your monthly budget limit."

        cursor.close()
        conn.close()
        return jsonify({
            'success': True,
            'is_anomaly': is_anomaly,
            'budget_alert': budget_alert
        })

    # GET: Filter by custom date range if provided
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    query = """
        SELECT t.*, c.category_name
        FROM transactions t
        JOIN categories c ON t.category_id = c.category_id
        WHERE t.user_id = %s
    """
    params = [user_id]
    if start_date and end_date:
        query += " AND t.trans_date BETWEEN %s AND %s"
        params.extend([start_date, end_date])

    query += " ORDER BY t.trans_date DESC, t.trans_id DESC"
    cursor.execute(query, tuple(params))
    rows = cursor.fetchall()
    for r in rows:
        r['amount'] = float(r['amount'])
        r['trans_date'] = str(r['trans_date'])

    cursor.close()
    conn.close()
    return jsonify(rows)


@app.route('/api/transactions/<int:trans_id>', methods=['DELETE'])
def delete_transaction(trans_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM transactions WHERE trans_id = %s AND user_id = %s", (trans_id, session['user_id']))
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({'success': True})


# ----------------------------------------------------------------------------
# MODULE 4 & 6: DASHBOARD AGGREGATION & AI PREDICTION
# ----------------------------------------------------------------------------
@app.route('/api/dashboard', methods=['GET'])
def dashboard_data():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user_id = session['user_id']

    start_date = request.args.get('start_date', datetime.now().strftime('%Y-%m-01'))
    end_date = request.args.get('end_date', datetime.now().strftime('%Y-%m-%d'))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Summary Totals for selected date range
    cursor.execute("""
        SELECT trans_type, SUM(amount) AS total
        FROM transactions
        WHERE user_id = %s AND trans_date BETWEEN %s AND %s
        GROUP BY trans_type
    """, (user_id, start_date, end_date))
    totals = {'Income': 0.0, 'Expense': 0.0}
    for row in cursor.fetchall():
        totals[row['trans_type']] = float(row['total'] or 0)

    # Category Breakdown for Doughnut Chart
    cursor.execute("""
        SELECT c.category_name, SUM(t.amount) AS total
        FROM transactions t
        JOIN categories c ON t.category_id = c.category_id
        WHERE t.user_id = %s AND t.trans_type = 'Expense' AND t.trans_date BETWEEN %s AND %s
        GROUP BY c.category_name
        ORDER BY total DESC
    """, (user_id, start_date, end_date))
    cat_breakdown = [{'category': r['category_name'], 'total': float(r['total'])} for r in cursor.fetchall()]

    # Full Historical Expenses for Scikit-Learn Prediction
    cursor.execute("""
        SELECT trans_date, amount
        FROM transactions
        WHERE user_id = %s AND trans_type = 'Expense'
        ORDER BY trans_date ASC
    """, (user_id,))
    all_expenses = [{'trans_date': str(r['trans_date']), 'amount': float(r['amount'])} for r in cursor.fetchall()]
    ai_forecast = predict_next_month_expense(all_expenses)

    cursor.close()
    conn.close()

    return jsonify({
        'total_income': totals['Income'],
        'total_expense': totals['Expense'],
        'net_balance': round(totals['Income'] - totals['Expense'], 2),
        'category_breakdown': cat_breakdown,
        'ai_forecast': ai_forecast
    })


# ----------------------------------------------------------------------------
# MODULE 5: BUDGET MANAGEMENT & ALERTS
# ----------------------------------------------------------------------------
@app.route('/api/budgets', methods=['GET', 'POST'])
def manage_budgets():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user_id = session['user_id']
    month_year = request.args.get('month_year', datetime.now().strftime('%Y-%m'))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        data = request.get_json()
        category_id = int(data['category_id'])
        limit_amount = float(data['limit_amount'])
        m_yr = data.get('month_year', month_year)

        cursor.execute("""
            INSERT INTO budgets (user_id, category_id, limit_amount, month_year)
            VALUES (%s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE limit_amount = VALUES(limit_amount)
        """, (user_id, category_id, limit_amount, m_yr))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'success': True})

    cursor.execute("""
        SELECT b.budget_id, b.category_id, c.category_name, b.limit_amount, b.month_year,
               COALESCE(SUM(t.amount), 0) AS spent_amount
        FROM budgets b
        JOIN categories c ON b.category_id = c.category_id
        LEFT JOIN transactions t ON t.user_id = b.user_id
             AND t.category_id = b.category_id
             AND t.trans_type = 'Expense'
             AND DATE_FORMAT(t.trans_date, '%Y-%m') = b.month_year
        WHERE b.user_id = %s AND b.month_year = %s
        GROUP BY b.budget_id, b.category_id, c.category_name, b.limit_amount, b.month_year
    """, (user_id, month_year))

    budgets = []
    for r in cursor.fetchall():
        limit_val = float(r['limit_amount'])
        spent_val = float(r['spent_amount'])
        pct = round((spent_val / limit_val) * 100, 1) if limit_val > 0 else 0
        status = 'SAFE'
        if pct >= 100:
            status = 'EXCEEDED'
        elif pct >= 80:
            status = 'WARNING'
        budgets.append({
            'budget_id': r['budget_id'],
            'category_name': r['category_name'],
            'limit_amount': limit_val,
            'spent_amount': spent_val,
            'percentage': pct,
            'status': status
        })

    cursor.close()
    conn.close()
    return jsonify(budgets)


# ----------------------------------------------------------------------------
# MODULE 8 & 9: RECURRING EXPENSES & SAVINGS GOALS (ADDED MODULES)
# ----------------------------------------------------------------------------
@app.route('/api/recurring', methods=['GET', 'POST'])
def manage_recurring():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user_id = session['user_id']
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        data = request.get_json()
        cursor.execute(
            "INSERT INTO recurring_expenses (user_id, title, amount, billing_day) VALUES (%s, %s, %s, %s)",
            (user_id, data['title'], float(data['amount']), int(data['billing_day']))
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'success': True})

    cursor.execute("SELECT * FROM recurring_expenses WHERE user_id = %s ORDER BY billing_day ASC", (user_id,))
    items = cursor.fetchall()
    for i in items:
        i['amount'] = float(i['amount'])
    cursor.close()
    conn.close()
    return jsonify(items)


@app.route('/api/goals', methods=['GET', 'POST'])
def manage_goals():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user_id = session['user_id']
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        data = request.get_json()
        cursor.execute(
            "INSERT INTO savings_goals (user_id, goal_name, target_amount, saved_amount, target_date) VALUES (%s, %s, %s, %s, %s)",
            (user_id, data['goal_name'], float(data['target_amount']), float(data.get('saved_amount', 0)), data['target_date'])
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'success': True})

    cursor.execute("SELECT * FROM savings_goals WHERE user_id = %s ORDER BY target_date ASC", (user_id,))
    goals = cursor.fetchall()
    for g in goals:
        g['target_amount'] = float(g['target_amount'])
        g['saved_amount'] = float(g['saved_amount'])
        g['target_date'] = str(g['target_date'])
    cursor.close()
    conn.close()
    return jsonify(goals)


# ----------------------------------------------------------------------------
# MODULE 7: MONTHLY REPORT CSV EXPORT
# ----------------------------------------------------------------------------
@app.route('/api/export_csv', methods=['GET'])
def export_csv():
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    user_id = session['user_id']

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT t.trans_date, t.trans_type, c.category_name, t.amount, t.description, t.is_anomaly
        FROM transactions t
        JOIN categories c ON t.category_id = c.category_id
        WHERE t.user_id = %s
        ORDER BY t.trans_date DESC
    """, (user_id,))
    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Date', 'Type', 'Category', 'Amount', 'Description', 'Anomaly Flag'])
    for r in rows:
        writer.writerow([r['trans_date'], r['trans_type'], r['category_name'], r['amount'], r['description'], r['is_anomaly']])

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=ExpenseIQ_Financial_Report.csv'}
    )


if __name__ == '__main__':
    app.run(debug=True, port=5000)