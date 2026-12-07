from django.urls import path

from accounts.views_full_admin import (
    CreateFullAdministratorView,
    SwitchWorkModeView,
)
from accounts.views_lab_staff_vet import (
    CompleteLabStaffVeterinarianProfileView,
)
from accounts.views_veterinarian_admin import VeterinarianPendingApprovalView

from . import views

app_name = "accounts"

urlpatterns = [
    # Authentication
    path("login/", views.LoginView.as_view(), name="login"),
    path(
        "histopathologist/login/",
        views.HistopathologistLoginView.as_view(),
        name="histopathologist_login",
    ),
    path(
        "logout/", views.logout_view, name="logout"
    ),  # Keep as function (simple redirect)
    path("register/", views.RegisterView.as_view(), name="register"),
    path(
        "password-reset/",
        views.PasswordResetRequestView.as_view(),
        name="password_reset_request",
    ),
    path(
        "password-reset/confirm/<str:token>/",
        views.PasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    # Email Verification
    path(
        "verify-email/<str:token>/",
        views.VerifyEmailView.as_view(),
        name="verify_email",
    ),
    path(
        "resend-verification/",
        views.ResendVerificationView.as_view(),
        name="resend_verification",
    ),
    # User Profile (Generic)
    path("profile/", views.ProfileView.as_view(), name="profile"),
    path(
        "lab-staff/signature/",
        views.LabStaffSignatureView.as_view(),
        name="lab_staff_signature",
    ),
    path(
        "lab-staff/signature/archivo/",
        views.LabStaffSignatureFileView.as_view(),
        name="lab_staff_signature_file",
    ),
    # Veterinarian Profile
    path(
        "veterinarian/complete-profile/",
        views.CompleteProfileView.as_view(),
        name="complete_profile",
    ),
    path(
        "veterinarian/profile/",
        views.VeterinarianProfileDetailView.as_view(),
        name="veterinarian_profile_detail",
    ),
    path(
        "veterinarian/profile/edit/",
        views.VeterinarianProfileEditView.as_view(),
        name="veterinarian_profile_edit",
    ),
    path(
        "veterinarian/profile/history/",
        views.VeterinarianProfileHistoryView.as_view(),
        name="veterinarian_profile_history",
    ),
    # Histopathologist Management (legacy redirect)
    path(
        "histopathologist/create/",
        views.redirect_create_histopathologist,
        name="create_histopathologist",
    ),
    path(
        "veterinarian/pending-approval/",
        VeterinarianPendingApprovalView.as_view(),
        name="veterinarian_pending_approval",
    ),
    path(
        "lab-staff/create/",
        views.CreateLaboratoryStaffView.as_view(),
        name="create_laboratory_staff",
    ),
    path(
        "admin/full-onboarding/",
        CreateFullAdministratorView.as_view(),
        name="create_full_administrator",
    ),
    path(
        "lab-staff/veterinarian-profile/",
        CompleteLabStaffVeterinarianProfileView.as_view(),
        name="complete_lab_staff_veterinarian",
    ),
    path(
        "work-mode/",
        SwitchWorkModeView.as_view(),
        name="switch_work_mode",
    ),
]
