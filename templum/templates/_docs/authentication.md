## Authentication and rights

The verifier says **who** is calling. It returns a model of the project from `{{ package }}/services/user/schemas.py`:

```python
class TokenClaims(BaseModel):
    user_id: UUID
```

A route takes it as `user: TokenClaims = Depends(BaseTokenVerifier.authenticate)`. The setup registers the verifier: `self.register(token_verifier, as_type=BaseTokenVerifier)`. Use `JwtVerifier`, `UserTokenVerifier` or `StaticTokenVerifier`, or inherit `BaseTokenVerifier` and write `verify`.

Users of the project itself are the battery `templum.batteries.services.users`, do not write your own: `UserService` keeps users, passwords and tokens, and `UserTokenVerifier(user_service)` returns the user, who then takes the place of `TokenClaims`. Fields of the project go to a model `class Employee(User)`. For browsers pass it a `SessionCookie`.

Functions at the top of a service's `router.py`, before its routes, say **what** they may do, like `_own_document` above. A function used only in its own router starts with an underscore; one that another router imports, like `visible_payer`, does not. A check every service needs, such as `current_admin`, is in `{{ package }}/services/user/access.py`.

* Rights are always checked in the router layer, by a dependency that returns the item: a route depends on `_own_document` and takes no `document_id`.
* Every route depends on `BaseTokenVerifier.authenticate` or on such a function, unless it is meant to be public.
* An item the caller may not see is a 404, an action they may not do is a 403.
* Lists are filtered in SQL, by an argument the router passes, never after the query.
* Code that calls services on behalf of a user without a router (an agent, a bot) passes what the user may see as a required argument.
