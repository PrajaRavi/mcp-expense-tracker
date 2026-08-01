from fastmcp import FastMCP
mcp=FastMCP(name="Expense tracker")
import sqlite3
import re
import json

import os
db_path=os.path.join(os.path.dirname(__file__),"expense.db")
def init_db():
  with sqlite3.connect(db_path) as c:
      c.execute("""
  CREATE TABLE IF NOT EXISTS expenses (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      date TEXT NOT NULL,          
      amount REAL NOT NULL,        
      category TEXT NOT NULL,      
      note TEXT);               
  
  """)
  

init_db()
@mcp.tool()
def add_expense(note:str,amount:int,date:str,category:str):
  with sqlite3.connect(db_path) as c:
    curr= c.execute("""
  INSERT INTO expenses (date, amount, category, note)
  VALUES (?, ?, ?, ?)
  """,(date,amount,category,note))
    return {'status':'ok',"id":curr.lastrowid}




@mcp.tool()
def handle_list_expenses(start_date: str = None, end_date: str = None):
    """
    Lists expenses between a start date and an end date.
    If dates are omitted or empty, lists all expenses.
    
    :param start_date: Optional start date in YYYY-MM-DD format
    :param end_date: Optional end date in YYYY-MM-DD format
    """
    date_pattern = r"^\d{4}-\d{2}-\d{2}$"
    
    # Clean and validate start_date
    if start_date and start_date.strip():
        start_date = start_date.strip()
        if not re.match(date_pattern, start_date):
            return json.dumps({
                "status": "error",
                "message": "Invalid start_date format. Expected YYYY-MM-DD."
            })
    else:
        start_date = None

    # Clean and validate end_date
    if end_date and end_date.strip():
        end_date = end_date.strip()
        if not re.match(date_pattern, end_date):
            return json.dumps({
                "status": "error",
                "message": "Invalid end_date format. Expected YYYY-MM-DD."
            })
    else:
        end_date = None

    # Verify start_date <= end_date if both are provided
    if start_date and end_date and start_date > end_date:
        return json.dumps({
            "status": "error",
            "message": f"start_date ({start_date}) cannot be later than end_date ({end_date})."
        })

    try:
        with sqlite3.connect(db_path) as c:
            cursor = c.cursor()

            # Dynamic query building avoids SQL type coercion errors
            query = """
            SELECT id, date, amount, category, COALESCE(note, '') AS note
            FROM expenses
            WHERE 1=1
            """
            params = []

            if start_date:
                query += " AND date(date) >= date(?)"
                params.append(start_date)

            if end_date:
                query += " AND date(date) <= date(?)"
                params.append(end_date)

            query += " ORDER BY date ASC, id ASC;"

            cursor.execute(query, params)
            rows = cursor.fetchall()

            # Map SQL rows to dictionaries
            expenses = [
                {
                    "id": r[0],
                    "date": r[1],
                    "amount": float(r[2]),
                    "category": r[3],
                    "note": r[4]
                }
                for r in rows
            ]

            # Accurately compute total spend
            total_amount = round(sum(item["amount"] for item in expenses), 2)

            return json.dumps({
                "status": "success",
                "count": len(expenses),
                "filter_start_date": start_date or "earliest",
                "filter_end_date": end_date or "latest",
                "total_amount": total_amount,
                "expenses": expenses
            })

    except sqlite3.Error as e:
        return json.dumps({
            "status": "error",
            "message": f"Database error during list: {str(e)}"
        })  
  

@mcp.tool()
def handle_summarize_expenses(start_date: str = None, end_date: str = None):
    """
    Summarizes expenses within a date range or the entire database if dates are omitted.
    Provides total spend, overall count, average expense, and a breakdown by category.
    
    :param start_date: Optional start date in YYYY-MM-DD format
    :param end_date: Optional end date in YYYY-MM-DD format
    """
    date_pattern = r"^\d{4}-\d{2}-\d{2}$"
    
    # -------------------------------------------------------------------------
    # Edge Case 1: Date Format Validation (if dates are provided)
    # -------------------------------------------------------------------------
    if start_date and start_date.strip():
        start_date = start_date.strip()
        if not re.match(date_pattern, start_date):
            return json.dumps({
                "status": "error",
                "message": "Invalid start_date format. Expected YYYY-MM-DD."
            })
    else:
        start_date = None

    if end_date and end_date.strip():
        end_date = end_date.strip()
        if not re.match(date_pattern, end_date):
            return json.dumps({
                "status": "error",
                "message": "Invalid end_date format. Expected YYYY-MM-DD."
            })
    else:
        end_date = None

    # -------------------------------------------------------------------------
    # Edge Case 2: Logical check (start_date > end_date)
    # -------------------------------------------------------------------------
    if start_date and end_date and start_date > end_date:
        return json.dumps({
            "status": "error",
            "message": f"start_date ({start_date}) cannot be later than end_date ({end_date})."
        })

    try:
        with sqlite3.connect(db_path) as c:
            cursor = c.cursor()

            # -------------------------------------------------------------------------
            # Step 1: Overall Summary Metrics
            # COALESCE ensures fallback boundaries ('0000-01-01' to '9999-12-31') if NULL
            # -------------------------------------------------------------------------
            summary_query = """
            SELECT 
                COUNT(*) AS total_count,
                COALESCE(SUM(amount), 0.0) AS total_amount,
                COALESCE(AVG(amount), 0.0) AS average_amount,
                MIN(date) AS earliest_date,
                MAX(date) AS latest_date
            FROM expenses
            WHERE date >= COALESCE(?, '0000-01-01')
              AND date <= COALESCE(?, '9999-12-31');
            """
            cursor.execute(summary_query, (start_date, end_date))
            summary_row = cursor.fetchone()

            total_count = summary_row[0]
            
            # -------------------------------------------------------------------------
            # Edge Case 3: Empty Database / No Records Found
            # -------------------------------------------------------------------------
            if total_count == 0:
                return json.dumps({
                    "status": "success",
                    "count": 0,
                    "filter_start_date": start_date or "all-time",
                    "filter_end_date": end_date or "all-time",
                    "total_amount": 0.0,
                    "average_amount": 0.0,
                    "category_breakdown": [],
                    "message": "No expenses recorded within the specified period."
                })

            total_amount = round(float(summary_row[1]), 2)
            average_amount = round(float(summary_row[2]), 2)
            db_earliest_date = summary_row[3]
            db_latest_date = summary_row[4]

            # -------------------------------------------------------------------------
            # Step 2: Category Breakdown
            # Groups expenses by category and calculates aggregate metrics per category
            # -------------------------------------------------------------------------
            category_query = """
            SELECT 
                category,
                COUNT(*) AS count,
                SUM(amount) AS total_amount,
                ROUND((SUM(amount) * 100.0 / ?), 2) AS percentage
            FROM expenses
            WHERE date >= COALESCE(?, '0000-01-01')
              AND date <= COALESCE(?, '9999-12-31')
            GROUP BY category
            ORDER BY total_amount DESC;
            """
            cursor.execute(category_query, (total_amount, start_date, end_date))
            category_rows = cursor.fetchall()

            category_breakdown = [
                {
                    "category": row[0],
                    "count": row[1],
                    "total_amount": round(float(row[2]), 2),
                    "percentage_of_total": float(row[3])
                }
                for row in category_rows
            ]

        # -------------------------------------------------------------------------
        # Return Structured JSON Payload for the LLM
        # -------------------------------------------------------------------------
        return json.dumps({
            "status": "success",
            "count": total_count,
            "filter_start_date": start_date or db_earliest_date,
            "filter_end_date": end_date or db_latest_date,
            "total_amount": total_amount,
            "average_amount": average_amount,
            "category_breakdown": category_breakdown
        })

    except sqlite3.Error as e:
        return json.dumps({
            "status": "error",
            "message": f"Database error during aggregation: {str(e)}"
        })  
  
  
  



@mcp.tool()
def handle_edit_expense_by_note(
    target_note: str,
    new_amount: float = None,
    new_category: str = None,
    new_date: str = None,
    new_note: str = None
):
    """
    Edits an expense record based on its note.
    
    :param db_path: Path to the SQLite database file
    :param target_note: The note string used to locate the record to edit
    :param new_amount: (Optional) Updated amount
    :param new_category: (Optional) Updated category
    :param new_date: (Optional) Updated date in YYYY-MM-DD format
    :param new_note: (Optional) Updated note string
    """
    # -------------------------------------------------------------------------
    # Edge Case 1: Validate input parameters
    # -------------------------------------------------------------------------
    if not target_note or not target_note.strip():
        return json.dumps({
            "status": "error",
            "message": "target_note parameter cannot be empty or blank."
        })

    cleaned_target_note = target_note.strip()

    # Verify at least one field is provided for updating
    if new_amount is None and new_category is None and new_date is None and new_note is None:
        return json.dumps({
            "status": "error",
            "message": "No update fields provided. Supply at least one of: new_amount, new_category, new_date, or new_note."
        })

    # Validate date format if provided
    if new_date and not re.match(r"^\d{4}-\d{2}-\d{2}$", new_date.strip()):
        return json.dumps({
            "status": "error",
            "message": "Invalid new_date format. Expected YYYY-MM-DD."
        })

    try:
        with sqlite3.connect(db_path) as c:
            cursor = c.cursor()

            # -------------------------------------------------------------------------
            # Step 1: Pre-flight check to verify matches and uniqueness
            # -------------------------------------------------------------------------
            select_query = """
            SELECT id, date, amount, category, COALESCE(note, '') 
            FROM expenses 
            WHERE note = ?;
            """
            cursor.execute(select_query, (cleaned_target_note,))
            matching_rows = cursor.fetchall()
            match_count = len(matching_rows)

            # Edge Case 2: No records found
            if match_count == 0:
                return json.dumps({
                    "status": "error",
                    "message": f"No expense record found matching note: '{cleaned_target_note}'."
                })

            # Edge Case 3: Multiple matching records found (Safety Safeguard)
            if match_count > 1:
                conflicting_records = [
                    {"id": r[0], "date": r[1], "amount": float(r[2]), "category": r[3], "note": r[4]}
                    for r in matching_rows
                ]
                return json.dumps({
                    "status": "error",
                    "message": f"Found {match_count} expenses with note '{cleaned_target_note}'. Refusing to update multiple records to prevent data corruption. Please update using unique 'id' instead.",
                    "matching_records": conflicting_records
                })

            # Extract existing record data (Unique Match)
            old_record = {
                "id": matching_rows[0][0],
                "date": matching_rows[0][1],
                "amount": float(matching_rows[0][2]),
                "category": matching_rows[0][3],
                "note": matching_rows[0][4]
            }

            # -------------------------------------------------------------------------
            # Step 2: Dynamically build UPDATE statement based on passed arguments
            # -------------------------------------------------------------------------
            update_fields = []
            params = []

            if new_amount is not None:
                update_fields.append("amount = ?")
                params.append(float(new_amount))

            if new_category is not None:
                update_fields.append("category = ?")
                params.append(new_category.strip())

            if new_date is not None:
                update_fields.append("date = ?")
                params.append(new_date.strip())

            if new_note is not None:
                update_fields.append("note = ?")
                params.append(new_note.strip())

            # Append the primary key target to parameters
            params.append(old_record["id"])

            update_query = f"""
            UPDATE expenses 
            SET {', '.join(update_fields)}
            WHERE id = ?;
            """

            cursor.execute(update_query, params)
            # Automatic commit handled by the context manager on exit

            # Build updated record object for response payload
            updated_record = {
                "id": old_record["id"],
                "date": new_date.strip() if new_date is not None else old_record["date"],
                "amount": float(new_amount) if new_amount is not None else old_record["amount"],
                "category": new_category.strip() if new_category is not None else old_record["category"],
                "note": new_note.strip() if new_note is not None else old_record["note"]
            }

        return json.dumps({
            "status": "success",
            "message": f"Successfully updated expense with note '{cleaned_target_note}'.",
            "previous_record": old_record,
            "updated_record": updated_record
        })

    except sqlite3.Error as e:
        return json.dumps({
            "status": "error",
            "message": f"Database error during update: {str(e)}"
        })


@mcp.tool()
def handle_delete_expense_by_note(note: str, exact_match: bool = True):
    """
    Deletes expenses based on note matching using context manager connection.
    
    :param db_path: Path to the SQLite database file
    :param note: The note string to match against
    :param exact_match: If True, matches exact note string. If False, performs substring search.
    """
    # -------------------------------------------------------------------------
    # Edge Case 1: Empty or whitespace-only note
    # -------------------------------------------------------------------------
    if not note or not note.strip():
        return json.dumps({
            "status": "error",
            "message": "Note parameter cannot be empty or blank."
        })

    cleaned_note = note.strip()

    try:
        # Context manager automatically handles commit on success and rollback on exception
        with sqlite3.connect(db_path) as c:
            cursor = c.cursor()

            # -------------------------------------------------------------------------
            # Step 1: Pre-flight SELECT check
            # Check matching records first to capture metadata for the response
            # -------------------------------------------------------------------------
            if exact_match:
                select_query = """
                SELECT id, date, amount, category, COALESCE(note, '') 
                FROM expenses 
                WHERE note = ?;
                """
                cursor.execute(select_query, (cleaned_note,))
            else:
                # Escape SQL wildcards (%) and (_) in user input for safe LIKE queries
                escaped_note = cleaned_note.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
                select_query = """
                SELECT id, date, amount, category, COALESCE(note, '') 
                FROM expenses 
                WHERE note LIKE ? ESCAPE '\\';
                """
                cursor.execute(select_query, (f"%{escaped_note}%",))

            matching_rows = cursor.fetchall()
            match_count = len(matching_rows)

            # -------------------------------------------------------------------------
            # Edge Case 2: Zero matching records found
            # -------------------------------------------------------------------------
            if match_count == 0:
                return json.dumps({
                    "status": "error",
                    "message": f"No expenses found matching the note: '{cleaned_note}'."
                })

            # Structure deleted records for LLM feedback
            deleted_records = [
                {
                    "id": r[0],
                    "date": r[1],
                    "amount": float(r[2]),
                    "category": r[3],
                    "note": r[4]
                }
                for r in matching_rows
            ]

            # -------------------------------------------------------------------------
            # Step 2: Execute DELETE
            # -------------------------------------------------------------------------
            if exact_match:
                delete_query = "DELETE FROM expenses WHERE note = ?;"
                cursor.execute(delete_query, (cleaned_note,))
            else:
                delete_query = "DELETE FROM expenses WHERE note LIKE ? ESCAPE '\\';"
                cursor.execute(delete_query, (f"%{escaped_note}%",))

            # Note: No explicit c.commit() needed here!
            # The 'with sqlite3.connect()' block commits automatically upon exiting cleanly.

        # Return success response outside the connection context
        return json.dumps({
            "status": "success",
            "deleted_count": match_count,
            "message": f"Successfully deleted {match_count} expense(s) matching note '{cleaned_note}'.",
            "deleted_expenses": deleted_records
        })

    except sqlite3.Error as e:
        # Automatic rollback happens inside context manager if a sqlite3 exception was raised
        return json.dumps({
            "status": "error",
            "message": f"Database error during deletion: {str(e)}"
        })
if __name__=="__main__":
  mcp.run()