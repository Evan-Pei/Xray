from datetime import datetime, timedelta
from io import BytesIO
import json

from flask import Blueprint, abort, render_template, request, send_file, jsonify
from flask_login import current_user, login_required
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

from models import Booking, Machine, User, DailyReport, DailyReportLog, db

web_bp = Blueprint("web", __name__, url_prefix="/")


def _parse_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _escape_like(value):
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@web_bp.route("/", methods=["GET"])
def index():
    machines = Machine.query.order_by(Machine.name.asc()).all()
    users = User.query.order_by(User.username.asc()).all()

    machine_id = request.args.get("machine_id", type=int)
    start_date_raw = (request.args.get("start_date") or "").strip()
    end_date_raw = (request.args.get("end_date") or "").strip()
    user_query = (request.args.get("user") or "").strip()
    search_performed = any([machine_id, start_date_raw, end_date_raw, user_query])

    bookings = []
    if search_performed:
        query = Booking.query.filter(Booking.is_deleted.is_(False))
        if machine_id:
            query = query.filter(Booking.machine_id == machine_id)

        start_date = _parse_date(start_date_raw)
        end_date = _parse_date(end_date_raw)
        if start_date:
            query = query.filter(Booking.end_time >= datetime.combine(start_date, datetime.min.time()))
        if end_date:
            query = query.filter(Booking.start_time <= datetime.combine(end_date, datetime.max.time()))
        if user_query:
            escaped_user_query = _escape_like(user_query)
            query = query.filter(Booking.applicant_name.ilike(f"%{escaped_user_query}%", escape="\\"))

        bookings = query.order_by(Booking.start_time.asc()).all()

    return render_template(
        "index.html",
        machines=machines,
        users=users,
        bookings=bookings,
        search_performed=search_performed,
        selected_machine_id=machine_id,
        selected_start_date=start_date_raw,
        selected_end_date=end_date_raw,
        selected_user=user_query,
    )


@web_bp.route("/dashboard", methods=["GET"])
@login_required
def dashboard():
    """Dashboard showing today's bookings and machines"""
    today = datetime.now().date()
    today_start = datetime.combine(today, datetime.min.time())
    today_end = datetime.combine(today, datetime.max.time())

    # Get bookings for today
    today_bookings = (
        Booking.query
        .filter(
            Booking.start_time >= today_start,
            Booking.end_time <= today_end,
            Booking.is_deleted == False,
        )
        .order_by(Booking.start_time.asc())
        .all()
    )

    machines = Machine.query.order_by(Machine.id.asc()).all()

    metrics = [
        {"label": "Total Machines", "value": len(machines)},
        {"label": "Bookings Today", "value": len(today_bookings)},
        {"label": "Pending Approvals", "value": sum(1 for b in today_bookings if b.status == "pending")},
    ]

    return render_template("dashboard.html", metrics=metrics, machines=machines, bookings=today_bookings)


@web_bp.route("/calendar", methods=["GET"])
@login_required
def calendar_view():
    """Calendar view showing all bookings"""
    today = datetime.now().date()
    try:
        year = int(request.args.get("year", today.year))
        month = int(request.args.get("month", today.month))
        if not (1 <= month <= 12):
            raise ValueError("invalid month")
    except (ValueError, TypeError):
        year, month = today.year, today.month

    qualified_users = [
        {"id": user.id, "username": user.username}
        for user in User.query.filter_by(is_qualified=True).order_by(User.username.asc()).all()
    ]

    return render_template(
        "calendar.html",
        init_year=year,
        init_month=month,
        today_year=today.year,
        today_month=today.month,
        today_day=today.day,
        current_username=current_user.username,
        current_user_id=current_user.id,
        current_user_is_admin=current_user.is_admin(),
        current_user_is_qualified=current_user.is_qualified,
        qualified_users=qualified_users,
    )


@web_bp.route("/bookings", methods=["GET"])
@login_required
def list_bookings():
    """List all bookings for current user"""
    user_bookings = (
        Booking.query
        .filter_by(user_id=current_user.id, is_deleted=False)
        .order_by(Booking.start_time.desc())
        .all()
    )
    return render_template("bookings.html", bookings=user_bookings)


@web_bp.route("/bookings/<int:booking_id>", methods=["GET"])
@login_required
def view_booking(booking_id: int):
    """View a specific booking"""
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.is_deleted:
        abort(404)
    if booking.user_id != current_user.id:
        abort(403)
    return render_template("booking_detail.html", booking=booking)


@web_bp.route("/bookings/create", methods=["GET", "POST"])
@login_required
def create_booking():
    """Create a new booking - placeholder route for calendar.html"""
    return render_template("index.html")


@web_bp.route("/bookings/<int:booking_id>/edit", methods=["GET", "POST"])
@login_required
def edit_booking(booking_id: int):
    """Edit an existing booking - placeholder route for calendar.html"""
    booking = db.session.get(Booking, booking_id)
    if booking is None or booking.is_deleted:
        abort(404)
    if booking.user_id != current_user.id and not current_user.is_admin():
        abort(403)
    return render_template("index.html")


# Daily Report Routes
@web_bp.route("/daily-report", methods=["GET"])
@login_required
def daily_report():
    """Daily Report main page"""
    machines = Machine.query.order_by(Machine.name.asc()).all()
    today = datetime.now().date()
    
    # Get today's report if it exists
    today_report = DailyReport.query.filter_by(report_date=today).first()
    
    # Get today's bookings to populate In-house FA list
    today_start = datetime.combine(today, datetime.min.time())
    today_end = datetime.combine(today, datetime.max.time())
    today_bookings = (
        Booking.query
        .filter(
            Booking.start_time >= today_start,
            Booking.end_time <= today_end,
            Booking.is_deleted == False,
        )
        .order_by(Booking.start_time.asc())
        .all()
    )
    
    return render_template(
        "daily_report.html",
        machines=machines,
        today_report=today_report,
        today_bookings=today_bookings,
        today=today,
    )


@web_bp.route("/daily-report/api/view", methods=["GET"])
@login_required
def daily_report_view():
    """API: View daily report for a specific date"""
    date_str = request.args.get("date")
    if not date_str:
        return jsonify({"error": "date parameter required"}), 400
    
    try:
        report_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"error": "Invalid date format"}), 400
    
    report = DailyReport.query.filter_by(report_date=report_date).first()
    if not report:
        return jsonify({"error": "Report not found"}), 404
    
    return jsonify(report.to_dict())


@web_bp.route("/daily-report/api/save", methods=["POST"])
@login_required
def daily_report_save():
    """API: Save or update daily report"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "No data provided"}), 400
    
    try:
        report_date = datetime.strptime(data["report_date"], "%Y-%m-%d").date()
    except (ValueError, KeyError):
        return jsonify({"error": "Invalid or missing report_date"}), 400
    
    # Find or create report
    report = DailyReport.query.filter_by(report_date=report_date).first()
    if not report:
        report = DailyReport(report_date=report_date, created_by_id=current_user.id)
    
    # Update fields
    report.inhouse_fa_data = data.get("inhouse_fa_data")
    report.outsourcing_fa_data = data.get("outsourcing_fa_data")
    report.inhouse_fa_list = data.get("inhouse_fa_list")
    report.outsourcing_fa_list = data.get("outsourcing_fa_list")
    
    db.session.add(report)
    db.session.commit()
    
    # Log the action
    log = DailyReportLog(
        daily_report_id=report.id,
        action="save",
        snapshot=report.to_dict(),
    )
    db.session.add(log)
    db.session.commit()
    
    return jsonify(report.to_dict())


@web_bp.route("/daily-report/api/export-daily", methods=["POST"])
@login_required
def daily_report_export_daily():
    """API: Export daily report to Excel"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "No data provided"}), 400
    
    try:
        report_date = datetime.strptime(data["report_date"], "%Y-%m-%d").date()
    except (ValueError, KeyError):
        return jsonify({"error": "Invalid or missing report_date"}), 400
    
    # Create workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Daily Report"
    
    # Set column widths
    ws.column_dimensions['A'].width = 20
    ws.column_dimensions['B'].width = 15
    ws.column_dimensions['C'].width = 20
    ws.column_dimensions['D'].width = 30
    
    # Header style
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    center_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    
    # Title
    ws['A1'] = f"Daily Report - {report_date.strftime('%Y-%m-%d')}"
    ws['A1'].font = Font(bold=True, size=14)
    ws.merge_cells('A1:D1')
    
    row = 3
    
    # In-house FA section
    ws[f'A{row}'] = "Inhouse FA"
    ws[f'A{row}'].font = Font(bold=True, size=12)
    ws[f'A{row}'].fill = PatternFill(start_color="D3D3D3", end_color="D3D3D3", fill_type="solid")
    row += 1
    
    headers = ["FA tool", "Status", "Event & Plan", "Loading"]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_alignment
        cell.border = border
    row += 1
    
    inhouse_data = data.get("inhouse_fa_data", [])
    for item in inhouse_data:
        ws.cell(row=row, column=1, value=item.get("fa_tool", ""))
        ws.cell(row=row, column=2, value=item.get("status", ""))
        ws.cell(row=row, column=3, value=item.get("event_plan", ""))
        ws.cell(row=row, column=4, value=item.get("loading", ""))
        row += 1
    
    row += 2
    
    # In-house FA list section
    ws[f'A{row}'] = "In-house FA list (daily)"
    ws[f'A{row}'].font = Font(bold=True, size=12)
    ws[f'A{row}'].fill = PatternFill(start_color="D3D3D3", end_color="D3D3D3", fill_type="solid")
    row += 1
    
    headers = ["FA tool", "Status", "Predicted completion date", "Purpose", "User", "Dept."]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_alignment
        cell.border = border
    row += 1
    
    inhouse_list = data.get("inhouse_fa_list", [])
    for item in inhouse_list:
        ws.cell(row=row, column=1, value=item.get("fa_tool", ""))
        ws.cell(row=row, column=2, value=item.get("status", ""))
        ws.cell(row=row, column=3, value=item.get("completion_date", ""))
        ws.cell(row=row, column=4, value=item.get("purpose", ""))
        ws.cell(row=row, column=5, value=item.get("user", ""))
        ws.cell(row=row, column=6, value=item.get("dept", ""))
        row += 1
    
    row += 2
    
    # Outsourcing FA section
    ws[f'A{row}'] = "Outsourcing FA"
    ws[f'A{row}'].font = Font(bold=True, size=12)
    ws[f'A{row}'].fill = PatternFill(start_color="D3D3D3", end_color="D3D3D3", fill_type="solid")
    row += 1
    
    headers = ["FA house", "Ongoing FA cases", "Completed FA cases (monthly)"]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_alignment
        cell.border = border
    row += 1
    
    outsourcing_data = data.get("outsourcing_fa_data", [])
    for item in outsourcing_data:
        ws.cell(row=row, column=1, value=item.get("fa_house", ""))
        ws.cell(row=row, column=2, value=item.get("ongoing", ""))
        ws.cell(row=row, column=3, value=item.get("completed", ""))
        row += 1
    
    row += 2
    
    # Outsourcing FA list section
    ws[f'A{row}'] = "Outsourcing FA list (daily)"
    ws[f'A{row}'].font = Font(bold=True, size=12)
    ws[f'A{row}'].fill = PatternFill(start_color="D3D3D3", end_color="D3D3D3", fill_type="solid")
    row += 1
    
    headers = ["FA tool", "Status", "Predicted completion date", "Purpose", "User", "Dept."]
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_alignment
        cell.border = border
    row += 1
    
    outsourcing_list = data.get("outsourcing_fa_list", [])
    for item in outsourcing_list:
        ws.cell(row=row, column=1, value=item.get("fa_tool", ""))
        ws.cell(row=row, column=2, value=item.get("status", ""))
        ws.cell(row=row, column=3, value=item.get("completion_date", ""))
        ws.cell(row=row, column=4, value=item.get("purpose", ""))
        ws.cell(row=row, column=5, value=item.get("user", ""))
        ws.cell(row=row, column=6, value=item.get("dept", ""))
        row += 1
    
    # Save to BytesIO
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    
    return send_file(
        output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name=f'Daily_Report_{report_date.strftime("%Y%m%d")}.xlsx'
    )


@web_bp.route("/daily-report/api/export-report", methods=["POST"])
@login_required
def daily_report_export_report():
    """API: Export report with loading data for a date range"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "No data provided"}), 400
    
    try:
        start_date = datetime.strptime(data["start_date"], "%Y-%m-%d").date()
        end_date = datetime.strptime(data["end_date"], "%Y-%m-%d").date()
    except (ValueError, KeyError):
        return jsonify({"error": "Invalid or missing date range"}), 400
    
    if start_date > end_date:
        return jsonify({"error": "start_date must be before end_date"}), 400
    
    # Create workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Loading Report"
    
    # Fetch all machines
    machines = Machine.query.order_by(Machine.name.asc()).all()
    
    # Header style
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    center_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    
    # Title
    ws['A1'] = f"Loading Report - {start_date.strftime('%Y-%m-%d')} to {end_date.strftime('%Y-%m-%d')}"
    ws['A1'].font = Font(bold=True, size=14)
    ws.merge_cells('A1:Z1')
    
    # Build date range
    current_date = start_date
    date_list = []
    while current_date <= end_date:
        date_list.append(current_date)
        current_date += timedelta(days=1)
    
    # Header row with dates
    ws['A3'] = "Machine / Date"
    ws['A3'].fill = header_fill
    ws['A3'].font = header_font
    ws['A3'].border = border
    
    for idx, date in enumerate(date_list, 2):
        col_letter = chr(64 + idx)  # A=65, B=66, etc.
        cell = ws[f'{col_letter}3']
        cell.value = date.strftime("%m-%d")
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_alignment
        cell.border = border
        ws.column_dimensions[col_letter].width = 12
    
    # Machine rows
    row = 4
    for machine in machines:
        ws.cell(row=row, column=1, value=machine.name)
        ws.cell(row=row, column=1).border = border
        
        for col_idx, date in enumerate(date_list, 2):
            cell = ws.cell(row=row, column=col_idx)
            # Get loading data from daily reports
            # For now, leave it empty - would populate from inhouse_fa_data loading field
            cell.value = ""
            cell.alignment = center_alignment
            cell.border = border
        
        row += 1
    
    # Save to BytesIO
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    
    return send_file(
        output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name=f'Loading_Report_{start_date.strftime("%Y%m%d")}_{end_date.strftime("%Y%m%d")}.xlsx'
    )

