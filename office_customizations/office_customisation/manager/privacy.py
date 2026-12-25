"""Keeps sensitive details out of Telegram and out of what the agent reads.

Always masked: PAN, GSTIN (it contains the PAN), Aadhaar, bank account and IFSC,
card numbers, passwords and OTPs. Client names are replaced by ERP codes unless
the settings allow names.
"""

import re

import frappe
from frappe.utils import cint

GSTIN = re.compile(r"(?<![A-Za-z0-9])\d{2}[A-Za-z]{5}\d{4}[A-Za-z][A-Za-z\d][Zz][A-Za-z\d](?![A-Za-z0-9])")
PAN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{5}\d{4}[A-Za-z](?![A-Za-z0-9])")
AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
IFSC = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{4}0[A-Za-z0-9]{6}(?![A-Za-z0-9])")
BANK_ACCOUNT = re.compile(r"(?i)((?:a\s*/\s*c|acc(?:oun)?t|acct|bank)\b[^\d\n]{0,25})(?<!\d)(\d{9,18})(?!\d)")
CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
OTP = re.compile(r"(?i)(\b(?:otp|one[\s-]?time\s+(?:password|code|pin)|verification\s+code)\b[^\d\n]{0,20})(\d{4,8})")
PASSWORD = re.compile(
	r"(?i)(\b(?:password|passwd|pwd|passcode|mpin|upi\s+pin|atm\s+pin)\b)(\s*(?:is|are|[:=\-])\s*|\s+)(\S+)"
)


def _luhn_ok(digits):
	total, alt = 0, False
	for ch in reversed(digits):
		n = int(ch)
		if alt:
			n *= 2
			if n > 9:
				n -= 9
		total += n
		alt = not alt
	return total % 10 == 0


def mask_sensitive(text):
	"""Return (masked text, list of what was found)."""
	if not text:
		return text or "", []
	found = []

	def swap(pattern, label, value):
		if pattern.search(value):
			found.append(label)
			return pattern.sub(f"[{label} removed]", value)
		return value

	def swap_group(pattern, label, value):
		if pattern.search(value):
			found.append(label)
			return pattern.sub(lambda m: m.group(1) + f"[{label} removed]", value)
		return value

	def swap_card(value):
		def repl(match):
			digits = re.sub(r"\D", "", match.group(0))
			if 13 <= len(digits) <= 19 and _luhn_ok(digits):
				found.append("card number")
				return "[card number removed]"
			return match.group(0)

		return CARD.sub(repl, value)

	def swap_password(value):
		def repl(match):
			# "password is X" or "password: X" always; "password X" only when X looks like a secret
			explicit = bool(match.group(2).strip())
			if explicit or re.search(r"[\d@#$%^&*!_]", match.group(3)):
				found.append("password")
				return match.group(1) + match.group(2) + "[password removed]"
			return match.group(0)

		return PASSWORD.sub(repl, value)

	text = swap_password(text)
	text = swap_card(text)
	text = swap_group(OTP, "OTP", text)
	text = swap_group(BANK_ACCOUNT, "bank account", text)
	text = swap(GSTIN, "GSTIN", text)
	text = swap(PAN, "PAN", text)
	text = swap(AADHAAR, "Aadhaar", text)
	text = swap(IFSC, "IFSC", text)
	return text, sorted(set(found))


def _client_map():
	"""Client and project names, longest first, with the ERP code that replaces each."""
	cached = frappe.cache.get_value("slv_manager_client_map")
	if cached is not None:
		return cached
	pairs = {}
	project_of_customer = {}
	for row in frappe.get_all("Project", fields=["name", "project_name", "customer"], limit=0):
		if row.project_name and row.project_name.strip().lower() != row.name.lower():
			pairs[row.project_name.strip()] = row.name
		if row.customer:
			project_of_customer.setdefault(row.customer, row.name)
	for row in frappe.get_all("Customer", fields=["name", "customer_name"], limit=0):
		name = (row.customer_name or row.name or "").strip()
		if not name:
			continue
		code = row.name if row.name.strip().lower() != name.lower() else project_of_customer.get(row.name)
		pairs.setdefault(name, code or "client")
	out = sorted(((k, v) for k, v in pairs.items() if len(k) >= 4), key=lambda kv: -len(kv[0]))
	frappe.cache.set_value("slv_manager_client_map", out, expires_in_sec=600)
	return out


def mask_client_names(text):
	if not text or cint(frappe.db.get_single_value("SLV Manager Settings", "allow_client_names")):
		return text or ""
	for name, code in _client_map():
		if name.lower() in text.lower():
			text = re.sub(r"(?i)(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", f"[{code}]", text)
	return text


def outbound(text):
	"""Everything that leaves the ERP for Telegram or for the agent goes through here."""
	masked, _found = mask_sensitive(text or "")
	return mask_client_names(masked)
