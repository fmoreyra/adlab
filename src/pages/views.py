import os
from datetime import timedelta

from django import get_version
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import FormView, TemplateView, View

from accounts.mixins import AdminRequiredMixin
from accounts.services.veterinarian_approval_service import (
    get_pending_veterinarians_count,
)
from pages.forms import DashboardAnnouncementForm
from pages.models import DashboardAnnouncement
from pages.services.dashboard_announcement_service import (
    render_message_safe,
    warm_banner_cache,
)
from pages.tat_utils import (
    report_tat_duration_expression,
    tat_duration_to_days,
)
from protocols.models import Protocol, Report

User = get_user_model()


class HomeView(TemplateView):
    """
    Landing page for AdLab Laboratory System.
    """

    template_name = "pages/landing.html"

    def get_context_data(self, **kwargs):
        """Add statistics and system information to context."""
        context = super().get_context_data(**kwargs)

        # Get some statistics for the dashboard
        total_protocols = Protocol.objects.count()
        total_users = User.objects.count()
        total_veterinarians = User.objects.filter(
            role=User.Role.VETERINARIO
        ).count()

        # Get recent protocols
        recent_protocols = Protocol.objects.select_related(
            "veterinarian"
        ).order_by("-created_at")[:5]

        context.update(
            {
                "debug": settings.DEBUG,
                "django_ver": get_version(),
                "python_ver": os.environ["PYTHON_VERSION"],
                "total_protocols": total_protocols,
                "total_users": total_users,
                "total_veterinarians": total_veterinarians,
                "recent_protocols": recent_protocols,
            }
        )

        return context


class DashboardView(LoginRequiredMixin, View):
    """
    Main dashboard view that renders role-specific dashboard.
    """

    def get(self, request, *args, **kwargs):
        """Render role-specific dashboard (honours active work mode)."""
        from accounts.work_modes import (
            MODE_ADMIN,
            MODE_LAB,
            MODE_VET,
            get_active_work_mode,
        )

        user = request.user
        mode = get_active_work_mode(request)

        if mode == MODE_VET and user.can_act_as_veterinarian:
            return VeterinarianDashboardView.as_view()(
                request, *args, **kwargs
            )
        if mode == MODE_ADMIN and user.is_admin_user:
            return AdminDashboardView.as_view()(request, *args, **kwargs)
        if mode == MODE_LAB and user.is_lab_staff:
            return LabStaffDashboardView.as_view()(request, *args, **kwargs)

        if user.is_veterinarian:
            return VeterinarianDashboardView.as_view()(
                request, *args, **kwargs
            )
        if user.is_admin_user:
            return AdminDashboardView.as_view()(request, *args, **kwargs)
        if user.is_lab_staff:
            return LabStaffDashboardView.as_view()(request, *args, **kwargs)

        # Default fallback
        return render(request, "pages/dashboard_default.html", {"user": user})


class VeterinarianDashboardView(LoginRequiredMixin, TemplateView):
    """
    Dashboard for veterinarians showing their protocols and statistics.
    """

    template_name = "pages/dashboard_veterinarian.html"

    def get(self, request, *args, **kwargs):
        """Handle GET request with permission checks."""
        user = request.user

        if not user.can_act_as_veterinarian and not user.is_admin_user:
            return redirect("pages:dashboard")

        if user.can_act_as_veterinarian:
            try:
                self.veterinarian = user.veterinarian_profile
                self.is_admin_preview = False
            except user.veterinarian_profile.RelatedObjectDoesNotExist:
                if user.is_admin_user:
                    return redirect("accounts:create_full_administrator")
                if user.role in (
                    user.Role.PERSONAL_LAB,
                    user.Role.HISTOPATOLOGO,
                ):
                    return redirect("accounts:complete_lab_staff_veterinarian")
                return redirect("accounts:complete_profile")
        else:
            self.veterinarian = None
            self.is_admin_preview = True

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Add veterinarian-specific context data."""
        context = super().get_context_data(**kwargs)
        user = self.request.user

        if getattr(self, "is_admin_preview", False):
            context.update(
                {
                    "user": user,
                    "is_admin_preview": True,
                    "veterinarian": None,
                    "active_protocols_count": 0,
                    "ready_reports_count": 0,
                    "monthly_protocols_count": 0,
                    "recent_protocols": [],
                }
            )
            return context

        veterinarian = self.veterinarian

        # Get statistics
        active_protocols = Protocol.objects.filter(
            veterinarian=veterinarian,
            status__in=[
                Protocol.Status.SUBMITTED,
                Protocol.Status.RECEIVED,
                Protocol.Status.PROCESSING,
                Protocol.Status.READY,
            ],
        ).count()

        ready_reports = Report.objects.filter(
            protocol__veterinarian=veterinarian, status=Report.Status.FINALIZED
        ).count()

        # Get current month start
        now = timezone.now()
        month_start = now.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )

        monthly_protocols = Protocol.objects.filter(
            veterinarian=veterinarian, submission_date__gte=month_start.date()
        ).count()

        # Get recent protocols
        recent_protocols = (
            Protocol.objects.filter(veterinarian=veterinarian)
            .select_related("veterinarian")
            .order_by("-updated_at")[:5]
        )

        context.update(
            {
                "user": user,
                "veterinarian": veterinarian,
                "active_protocols_count": active_protocols,
                "ready_reports_count": ready_reports,
                "monthly_protocols_count": monthly_protocols,
                "recent_protocols": recent_protocols,
            }
        )

        return context


class LabStaffDashboardView(LoginRequiredMixin, TemplateView):
    """
    Dashboard for laboratory staff showing processing queue and statistics.

    For staff with can_create_reports=True, also shows report-related information.
    """

    template_name = "pages/dashboard_lab_staff.html"

    def get(self, request, *args, **kwargs):
        """Handle GET request with permission checks."""
        user = self.request.user

        # Early return if not lab staff
        if not user.is_lab_staff:
            return redirect("pages:dashboard")

        # Check if user has laboratory staff profile and get permissions
        self.laboratory_staff = user.lab_staff_profile
        if self.laboratory_staff:
            self.can_create_reports = (
                self.laboratory_staff.can_create_reports
                and self.laboratory_staff.is_active
            )
        else:
            # User is lab staff but has no profile - default to no report creation
            self.can_create_reports = False

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Add lab staff-specific context data."""
        context = super().get_context_data(**kwargs)
        user = self.request.user

        # Get basic lab staff statistics
        pending_reception = Protocol.objects.filter(
            status=Protocol.Status.SUBMITTED
        ).count()

        processing_count = Protocol.objects.filter(
            status__in=[Protocol.Status.RECEIVED, Protocol.Status.PROCESSING]
        ).count()

        # Get today's received protocols
        today = timezone.now().date()
        today_received = Protocol.objects.filter(
            status__in=[Protocol.Status.RECEIVED, Protocol.Status.PROCESSING],
            reception_date__date=today,
        ).count()

        # Get processing queue
        processing_queue = (
            Protocol.objects.filter(
                status__in=[
                    Protocol.Status.RECEIVED,
                    Protocol.Status.PROCESSING,
                ]
            )
            .select_related("veterinarian")
            .order_by("reception_date")[:10]
        )

        context.update(
            {
                "user": user,
                "can_create_reports": self.can_create_reports,
                "pending_reception_count": pending_reception,
                "processing_count": processing_count,
                "today_received_count": today_received,
                "processing_queue": processing_queue,
            }
        )

        # Add report-related data if user can create reports
        if self.can_create_reports:
            from django.core.cache import cache

            from protocols.models import Report

            # Cache report dashboard data for 2 minutes
            cache_key = f"lab_staff_reports_dashboard_{user.id}"
            report_data = cache.get(cache_key)

            if report_data is None:
                # Get report statistics
                now = timezone.now()
                month_start = now.replace(
                    day=1, hour=0, minute=0, second=0, microsecond=0
                )

                # Get all statistics in one query using aggregation
                stats = Report.objects.aggregate(
                    pending_count=Count(
                        "id", filter=Q(status=Report.Status.DRAFT)
                    ),
                    monthly_count=Count(
                        "id",
                        filter=Q(
                            status=Report.Status.FINALIZED,
                            updated_at__gte=month_start,
                        ),
                    ),
                    avg_tat=Avg(report_tat_duration_expression()),
                )

                # Get pending reports list
                pending_reports_list = (
                    Report.objects.filter(status=Report.Status.DRAFT)
                    .select_related("protocol__veterinarian")
                    .order_by("created_at")[:10]
                )

                report_data = {
                    "pending_reports_count": stats["pending_count"] or 0,
                    "monthly_reports_count": stats["monthly_count"] or 0,
                    "avg_report_time": round(
                        tat_duration_to_days(stats["avg_tat"]), 1
                    ),
                    "pending_reports_list": list(pending_reports_list),
                }

                cache.set(cache_key, report_data, 120)  # Cache for 2 minutes

            # Add report data to context
            context.update(
                {
                    "pending_reports_count": report_data[
                        "pending_reports_count"
                    ],
                    "monthly_reports_count": report_data[
                        "monthly_reports_count"
                    ],
                    "avg_report_time": report_data["avg_report_time"],
                    "pending_reports": report_data["pending_reports_list"],
                }
            )

        return context


class AdminDashboardView(LoginRequiredMixin, TemplateView):
    """
    Dashboard for administrators showing system statistics and health.
    """

    template_name = "pages/dashboard_admin.html"

    def get(self, request, *args, **kwargs):
        """Handle GET request with permission checks."""
        user = request.user

        # Early return if not admin
        if not user.is_admin_user:
            return redirect("pages:dashboard")

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Add admin-specific context data."""
        context = super().get_context_data(**kwargs)
        user = self.request.user

        # Get current year and month
        now = timezone.now()
        year_start = now.replace(
            month=1, day=1, hour=0, minute=0, second=0, microsecond=0
        )
        month_start = now.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )

        # Get system statistics
        total_protocols = Protocol.objects.filter(
            submission_date__gte=year_start.date()
        ).count()

        completed_reports = Report.objects.filter(
            status=Report.Status.FINALIZED, updated_at__gte=month_start
        ).count()

        total_users = User.objects.filter(is_active=True).count()

        # Get active users (logged in last 30 days)
        thirty_days_ago = now - timedelta(days=30)
        active_users = User.objects.filter(
            last_login_at__gte=thirty_days_ago
        ).count()

        # Calculate average TAT (simplified)
        avg_tat_days = 0
        completed_protocols = Protocol.objects.filter(
            status=Protocol.Status.REPORT_SENT, reception_date__isnull=False
        ).order_by("-updated_at")[:100]

        if completed_protocols:
            total_days = 0
            count = 0
            for protocol in completed_protocols:
                if protocol.reception_date:
                    days = (
                        protocol.updated_at.date()
                        - protocol.reception_date.date()
                    ).days
                    if days >= 0:
                        total_days += days
                        count += 1

            if count > 0:
                avg_tat_days = round(total_days / count, 1)

        # Get recent activities (simplified)
        recent_activities = [
            {
                "icon": "file-text",
                "title": "Protocolos este año",
                "description": f"{total_protocols} protocolos registrados",
                "timestamp": year_start,
            },
            {
                "icon": "check-circle",
                "title": "Reportes este mes",
                "description": f"{completed_reports} reportes completados",
                "timestamp": month_start,
            },
            {
                "icon": "users",
                "title": "Usuarios activos",
                "description": f"{active_users} usuarios en los últimos 30 días",
                "timestamp": thirty_days_ago,
            },
        ]

        context.update(
            {
                "user": user,
                "total_protocols_count": total_protocols,
                "completed_reports_count": completed_reports,
                "total_users_count": total_users,
                "active_users_count": active_users,
                "avg_tat_days": avg_tat_days,
                "recent_activities": recent_activities,
                "pending_veterinarians_count": get_pending_veterinarians_count(),
            }
        )

        return context


class ManagementDashboardView(LoginRequiredMixin, TemplateView):
    """
    Management dashboard for laboratory oversight and KPIs.

    Accessible by: lab staff, histopathologists, and admin users.
    """

    template_name = "pages/management_dashboard.html"

    def get(self, request, *args, **kwargs):
        """Handle GET request with permission checks."""
        user = request.user

        # Early return if not management user
        if not (
            user.is_lab_staff or user.is_histopathologist or user.is_admin_user
        ):
            return redirect("pages:dashboard")

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Add management dashboard context data."""
        context = super().get_context_data(**kwargs)
        user = self.request.user

        # Add user information
        context.update(
            {
                "user": user,
                "is_management_user": True,
            }
        )

        return context


class DashboardAnnouncementEditView(AdminRequiredMixin, FormView):
    """
    Admin-only view to edit the site-wide dashboard communication banner.
    """

    form_class = DashboardAnnouncementForm
    template_name = "pages/dashboard_announcement_edit.html"
    success_url = reverse_lazy("pages:dashboard_admin")

    def get_initial(self):
        """Load current singleton values into the form."""
        announcement = DashboardAnnouncement.get_singleton()
        return {
            "message": announcement.message,
            "is_active": announcement.is_active,
        }

    def get_context_data(self, **kwargs):
        """Add preview HTML and formatting help to context."""
        context = super().get_context_data(**kwargs)
        announcement = DashboardAnnouncement.get_singleton()
        preview_html = ""
        if self.request.method == "POST":
            action = self.request.POST.get("action", "save")
            if action == "preview":
                form = self.get_form()
                if form.is_valid():
                    preview_html = render_message_safe(
                        form.cleaned_data.get("message", "")
                    )
        elif announcement.message.strip():
            preview_html = render_message_safe(announcement.message)
        context["preview_html"] = preview_html
        context["announcement"] = announcement
        return context

    def post(self, request, *args, **kwargs):
        """Handle preview without saving."""
        if request.POST.get("action") == "preview":
            form = self.get_form()
            if form.is_valid():
                return self.render_to_response(
                    self.get_context_data(form=form)
                )
            return self.form_invalid(form)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        """Save announcement, invalidate cache, and queue notifications."""
        message = form.cleaned_data.get("message", "")
        is_active = form.cleaned_data.get("is_active", False)

        announcement, hash_changed, _previous_hash = (
            DashboardAnnouncement.update_announcement(
                message=message,
                is_active=is_active,
                user=self.request.user,
            )
        )

        def _after_commit():
            warm_banner_cache()
            should_notify = is_active and message.strip() and hash_changed
            if should_notify:
                from pages.tasks import notify_dashboard_announcement_update

                notify_dashboard_announcement_update.delay(announcement.pk)

        transaction.on_commit(_after_commit)

        if is_active and message.strip():
            messages.success(
                self.request,
                "Aviso guardado. Los usuarios verán el banner en sus "
                "dashboards y recibirán una notificación.",
            )
        else:
            messages.success(
                self.request,
                "Aviso guardado. El banner no se muestra mientras esté "
                "inactivo o vacío.",
            )

        return super().form_valid(form)


def permission_denied_view(request, exception=None):
    """
    Custom 403 Forbidden error handler.
    Renders the 403.html template with proper context.
    """
    return render(request, "403.html", {"user": request.user}, status=403)
