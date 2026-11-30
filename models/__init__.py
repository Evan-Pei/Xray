from datetime import datetime, timezone
import os

from flask_login import LoginManager, UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash


db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "auth.login"


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=True)
    email = db.Column(db.String(255), unique=True, nullable=True)
    oauth_provider = db.Column(db.String(50), nullable=True)
    oauth_id = db.Column(db.String(255), nullable=True)
    is_qualified = db.Column(db.Boolean, nullable=False, default=False)
    bookings = db.relationship("Booking", back_populates="user", lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    def is_admin(self):
        username = (self.username or "").casefold()
        configured_admin = os.environ.get("ADMIN_USERNAME", "admin").casefold()
        return username in {configured_admin, "admin", "evan"}


class Machine(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    description = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="online")
    bookings = db.relationship("Booking", back_populates="machine", lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "status": self.status,
        }


class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    purpose = db.Column(db.Text, nullable=False)
    applicant_name = db.Column(db.String(80), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)
    end_time = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    is_deleted = db.Column(db.Boolean, nullable=False, default=False)
    deleted_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )
    machine_id = db.Column(db.Integer, db.ForeignKey("machine.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)

    machine = db.relationship("Machine", back_populates="bookings")
    user = db.relationship("User", back_populates="bookings")
    history = db.relationship(
        "BookingHistory",
        back_populates="booking",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="BookingHistory.changed_at",
    )

    def to_dict(self, current_user_id=None, current_user_is_admin=False):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "title": self.title,
            "purpose": self.purpose,
            "applicant_name": self.applicant_name,
            "start": self.start_time.isoformat(),
            "end": self.end_time.isoformat(),
            "status": self.status,
            "machine_id": self.machine_id,
            "machine_name": self.machine.name,
            "can_edit": current_user_is_admin or current_user_id == self.user_id,
        }

    def snapshot(self):
        return {
            "id": self.id,
            "title": self.title,
            "purpose": self.purpose,
            "applicant_name": self.applicant_name,
            "start": self.start_time.isoformat(),
            "end": self.end_time.isoformat(),
            "status": self.status,
            "machine_id": self.machine_id,
            "machine_name": self.machine.name,
            "is_deleted": self.is_deleted,
        }


class BookingHistory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), nullable=False)
    action = db.Column(db.String(20), nullable=False)
    changed_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    snapshot = db.Column(db.JSON, nullable=False)

    booking = db.relationship("Booking", back_populates="history")

    def to_dict(self):
        return {
            "id": self.id,
            "action": self.action,
            "changed_at": self.changed_at.isoformat(),
            "snapshot": self.snapshot,
        }


class DailyReport(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    report_date = db.Column(db.Date, nullable=False, index=True)
    
    # In-house FA section
    inhouse_fa_data = db.Column(db.JSON, nullable=True)
    
    # Outsourcing FA section
    outsourcing_fa_data = db.Column(db.JSON, nullable=True)
    
    # In-house FA list
    inhouse_fa_list = db.Column(db.JSON, nullable=True)
    
    # Outsourcing FA list
    outsourcing_fa_list = db.Column(db.JSON, nullable=True)
    
    # Metadata
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)
    
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    
    def to_dict(self):
        return {
            "id": self.id,
            "report_date": self.report_date.isoformat(),
            "inhouse_fa_data": self.inhouse_fa_data,
            "outsourcing_fa_data": self.outsourcing_fa_data,
            "inhouse_fa_list": self.inhouse_fa_list,
            "outsourcing_fa_list": self.outsourcing_fa_list,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class DailyReportLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    daily_report_id = db.Column(db.Integer, db.ForeignKey("daily_report.id"), nullable=False)
    action = db.Column(db.String(20), nullable=False)
    changed_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    snapshot = db.Column(db.JSON, nullable=False)
    
    daily_report = db.relationship("DailyReport")
    
    def to_dict(self):
        return {
            "id": self.id,
            "action": self.action,
            "changed_at": self.changed_at.isoformat(),
            "snapshot": self.snapshot,
        }


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

MACHINE_STATUS_ONLINE = "online"
MACHINE_STATUS_OFFLINE = "offline"
MACHINE_STATUS_MAINTENANCE = "maintenance"
MACHINE_VALID_STATUSES = {
    MACHINE_STATUS_ONLINE,
    MACHINE_STATUS_OFFLINE,
    MACHINE_STATUS_MAINTENANCE,
}
