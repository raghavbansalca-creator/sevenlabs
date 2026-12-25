app_name = "office_customizations"
app_title = "Office customisation"
app_publisher = "SLV"
app_description = "OC"
app_email = "raghavbansalca@gmail.com"
app_license = "mit"

# Logo for /desk app picker + /apps screen.
# Without this, frappe v16's boot.app_data defaults app_logo_url to an ARRAY
# wrapping the frappe logo — and the tile renderer silently skips array values,
# so the Office customisation tile never appears on /desk. Setting this hook as
# a STRING is what makes the tile show. See frappe-learnings #15.
app_logo_url = "/assets/office_customizations/images/slv_logo.svg"

fixtures = [
	{"dt": "Custom Field",    "filters": [["module", "=", "Office customisation"]]},
	{"dt": "Property Setter", "filters": [["module", "=", "Office customisation"]]},
	{"dt": "Client Script",   "filters": [["module", "=", "Office customisation"]]},
	{"dt": "Server Script",   "filters": [["module", "=", "Office customisation"]]},
	{"dt": "Web Page",        "filters": [["module", "=", "Office customisation"]]},
	# Custom DocPerm has no module field — filter by parent doctype.
	# Currently customized: User (open read for task-assignment), Comment (so non-admins can post + read task comments).
	{"dt": "Custom DocPerm",  "filters": [["parent", "in", ["User", "Comment"]]]},
]

# Auto-clear old notification logs (keep 90 days)
default_log_clearing_doctypes = {
	"Notification Log OC": 90,
	"Telegram Update": 30,
	"Manager Message": 180,
	"Manager Audit Log": 365,
}

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "office_customizations",
		"logo": "/assets/office_customizations/images/slv_logo.svg",
		"title": "Office customisation",
		"route": "/app/slv-sop-discovery",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/office_customizations/css/office_customizations.css"
app_include_js = "/assets/office_customizations/js/quick_task.js"

# include js, css files in header of web template
# web_include_css = "/assets/office_customizations/css/office_customizations.css"
web_include_js = "/assets/office_customizations/js/quick_task.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "office_customizations/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
	"Work Order": "public/js/work_order.js",
	"Project": "public/js/project_task_board.js",
	"SOP Discovery Engagement": "public/js/sop_discovery_engagement.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "office_customizations/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "office_customizations.utils.jinja_methods",
# 	"filters": "office_customizations.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "office_customizations.install.before_install"
# after_install = "office_customizations.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "office_customizations.uninstall.before_uninstall"
# after_uninstall = "office_customizations.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "office_customizations.utils.before_app_install"
# after_app_install = "office_customizations.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "office_customizations.utils.before_app_uninstall"
# after_app_uninstall = "office_customizations.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "office_customizations.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Task": {
		"on_update": "office_customizations.office_customisation.doc_events.task_events.on_update",
		"after_insert": "office_customizations.office_customisation.doc_events.task_events.after_insert",
	}
}

# Scheduled Tasks
# ---------------

after_migrate = [
	"office_customizations.office_customisation.setup.seed_sop_options.run",
	"office_customizations.office_customisation.setup.seed_sop_workspace.run",
]

scheduler_events = {
	"cron": {
		# Manager bot: checks every 5 minutes whether the plan, follow-up or report is due
		"*/5 * * * *": [
			"office_customizations.office_customisation.manager.jobs.tick",
		],
		# Phase 2: Daily task follow-up at 9 AM
		"0 9 * * *": [
			"office_customizations.office_customisation.automation.task_followup.run",
		],
		# Phase 2: Timesheet compliance check at 6 PM
		"0 18 * * *": [
			"office_customizations.office_customisation.automation.timesheet_compliance.run",
		],
		# Phase 2: Stuck task scanner every 4 hours
		"0 */4 * * *": [
			"office_customizations.office_customisation.doc_events.task_events.scan_stuck_tasks",
		],
		# Phase 1: Weekly digest on Monday 8 AM
		"0 8 * * 1": [
			"office_customizations.office_customisation.automation.scheduler.run_weekly_digest",
		],
	},
	"daily_long": [
		"office_customizations.office_customisation.automation.scheduler.run_daily_notifications",
	],
}

# Testing
# -------

# before_tests = "office_customizations.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "office_customizations.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "office_customizations.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "office_customizations.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["office_customizations.utils.before_request"]
# after_request = ["office_customizations.utils.after_request"]

# Job Events
# ----------
# before_job = ["office_customizations.utils.before_job"]
# after_job = ["office_customizations.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"office_customizations.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

