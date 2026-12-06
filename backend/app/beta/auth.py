import re

import httpx

from ..core import APIError
from .store import IDENTITY, email_address

OTP = re.compile(r"[0-9]{6}\Z")
INVALID = "The email or code could not be verified."


class SupabaseAuth:
    def __init__(self, url, publishable, secret, client):
        self.base = url + "/auth/v1"
        self.publishable, self.secret, self.client = publishable, secret, client

    async def request(self, route, *, data=None, method="POST", admin=False):
        key = self.secret if admin else self.publishable
        headers = {"apikey": key, "Content-Type": "application/json"}
        if admin and not key.startswith("sb_secret_"):
            headers["Authorization"] = "Bearer " + key
        try:
            return await self.client.request(method, self.base + route, headers=headers, json=data,
                                             timeout=8, follow_redirects=False)
        except httpx.RequestError as error:
            raise APIError(503, "Account verification is temporarily unavailable.") from error

    async def invite(self, email):
        response = await self.request("/invite", data={"email": email}, admin=True)
        if not response.is_success:
            raise APIError(503, "The email provider could not send this invitation. Check the address and mail setup.")

    async def send(self, email):
        response = await self.request("/otp", data={"email": email, "create_user": False})
        if response.status_code >= 500:
            raise APIError(503, "The email service is temporarily unavailable.")

    async def verify(self, email, code, mode):
        if not isinstance(code, str) or not OTP.fullmatch(code.strip()):
            raise APIError(400, "Enter the six-digit code from your email.")
        response = await self.request("/verify", data={"email": email, "token": code.strip(), "type": mode})
        if not response.is_success:
            raise APIError(401, INVALID)
        try:
            packet = response.json()
            user = packet["user"]
            identity = user["id"]
            if (not isinstance(identity, str) or not IDENTITY.fullmatch(identity) or not user.get("email_confirmed_at")
                    or user.get("is_anonymous") is True or email_address(user["email"]) != email):
                raise ValueError("Unverified email")
        except (ValueError, KeyError, TypeError, APIError) as error:
            raise APIError(401, INVALID) from error
        # The browser uses the app cookie. Revoke the unused Supabase refresh session.
        if isinstance(bearer := packet.get("access_token"), str) and len(bearer) < 5000:
            try:
                await self.client.post(self.base + "/logout", params={"scope": "local"}, timeout=5, follow_redirects=False,
                                       headers={"apikey": self.publishable, "Authorization": "Bearer " + bearer})
            except httpx.RequestError:
                pass
        return identity

    async def delete(self, identity):
        result = await self.request("/admin/users/" + identity, method="DELETE", admin=True)
        if not result.is_success and result.status_code != 404:
            raise APIError(503, "Supabase Auth could not remove this account. Retry cleanup.")
