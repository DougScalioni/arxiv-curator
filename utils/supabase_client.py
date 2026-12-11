"""Supabase client factories."""
import os
from supabase import create_client, Client, ClientOptions


def get_admin_client() -> Client:
    """Service role client — bypasses RLS. Used by the fetcher and server-side DB ops."""
    return create_client(
        os.environ["SUPABASE_URL"],
        os.environ["SUPABASE_SERVICE_ROLE_KEY"],
    )


def get_anon_client() -> Client:
    """Anon key client — used for auth operations (sign-in, verify token).

    Uses the implicit flow so magic links return tokens in the URL fragment
    (#access_token=...), which login.html reads. supabase-py defaults to PKCE,
    which returns ?code=... instead and needs a code verifier that this
    stateless, per-request client can't keep.
    """
    return create_client(
        os.environ["SUPABASE_URL"],
        os.environ["SUPABASE_ANON_KEY"],
        options=ClientOptions(flow_type="implicit"),
    )
