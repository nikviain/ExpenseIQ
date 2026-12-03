-- ============================================================================
-- Filename: schema.sql
-- Description: MySQL 8.0 Database Schema for ExpenseIQ
-- ============================================================================

CREATE DATABASE IF NOT EXISTS expenseiq_db;
USE expenseiq_db;

-- 1. Users Table
CREATE TABLE IF NOT EXISTS users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(100) NOT NULL,
    email VARCHAR(120) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Categories Table (Supports system defaults where user_id IS NULL and custom user categories)
CREATE TABLE IF NOT EXISTS categories (
    category_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NULL,
    category_name VARCHAR(50) NOT NULL,
    type ENUM('Income', 'Expense') NOT NULL,
    UNIQUE KEY unique_default_cat (user_id, category_name, type),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- 3. Transactions Table
CREATE TABLE IF NOT EXISTS transactions (
    trans_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    category_id INT NOT NULL,
    amount DECIMAL(10, 2) NOT NULL,
    trans_type ENUM('Income', 'Expense') NOT NULL,
    trans_date DATE NOT NULL,
    description VARCHAR(255) NULL,
    is_anomaly BOOLEAN DEFAULT FALSE,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (category_id) REFERENCES categories(category_id) ON DELETE RESTRICT,
    INDEX idx_user_date (user_id, trans_date)
);

-- 4. Budgets Table
CREATE TABLE IF NOT EXISTS budgets (
    budget_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    category_id INT NOT NULL,
    limit_amount DECIMAL(10, 2) NOT NULL,
    month_year VARCHAR(7) NOT NULL, -- Format: YYYY-MM
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (category_id) REFERENCES categories(category_id) ON DELETE CASCADE,
    UNIQUE KEY unique_user_cat_month (user_id, category_id, month_year)
);

-- 5. Recurring Expenses & Subscriptions Table
CREATE TABLE IF NOT EXISTS recurring_expenses (
    recurring_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    title VARCHAR(100) NOT NULL,
    amount DECIMAL(10, 2) NOT NULL,
    billing_day TINYINT UNSIGNED NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- 6. Savings Goals Table
CREATE TABLE IF NOT EXISTS savings_goals (
    goal_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    goal_name VARCHAR(100) NOT NULL,
    target_amount DECIMAL(10, 2) NOT NULL,
    saved_amount DECIMAL(10, 2) DEFAULT 0.00,
    target_date DATE NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- Insert Default System Categories (Idempotent)
INSERT IGNORE INTO categories (user_id, category_name, type) VALUES
(NULL, 'Salary', 'Income'),
(NULL, 'Freelance', 'Income'),
(NULL, 'Investments', 'Income'),
(NULL, 'Food & Dining', 'Expense'),
(NULL, 'Rent & Housing', 'Expense'),
(NULL, 'Utilities & Bills', 'Expense'),
(NULL, 'Transportation', 'Expense'),
(NULL, 'Entertainment', 'Expense'),
(NULL, 'Healthcare', 'Expense'),
(NULL, 'Shopping', 'Expense');