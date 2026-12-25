## Routers

```python
document_router = APIRouter(prefix="/documents", tags=["documents"])


async def _own_document(
    document_id: UUID,
    user: TokenClaims = Depends(BaseTokenVerifier.authenticate),
    documents: DocumentService = Depends(DependencyInjector.provide(DocumentService)),
) -> Document:
    """The document of the path; 404 for a missing one and for another user's."""
    not_found = HTTPException(status.HTTP_404_NOT_FOUND, "no such document")
    try:
        document = await documents.get(document_id)
    except DocumentNotFound as error:
        raise not_found from error
    if document.created_by != user.user_id:
        raise not_found
    return document


@document_router.post("", status_code=status.HTTP_201_CREATED)
async def create_document(
    body: DocumentCreate,
    user: TokenClaims = Depends(BaseTokenVerifier.authenticate),
    documents: DocumentService = Depends(DependencyInjector.provide(DocumentService)),
) -> Document:
    return await documents.create(body, user.user_id)


@document_router.get("")
async def list_documents(
    user: TokenClaims = Depends(BaseTokenVerifier.authenticate),
    documents: DocumentService = Depends(DependencyInjector.provide(DocumentService)),
) -> list[Document]:
    return await documents.list_by_user(user.user_id)


@document_router.get("/{document_id}")
async def get_document(
    document: Document = Depends(_own_document),
) -> Document:
    return document


@document_router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document: Document = Depends(_own_document),
    documents: DocumentService = Depends(DependencyInjector.provide(DocumentService)),
) -> None:
    await documents.delete(document.id)
```

* A router is the module's `APIRouter`, included in `{{ package }}/api.py`, each with a line of its own: `api.include_router(document_router)`. No loops and no lists of routers.
* Dependencies are written out in the parameters of every route: `documents: DocumentService = Depends(DependencyInjector.provide(DocumentService))`. No `Annotated`, and no names for repeated dependencies: a route must be readable without following links.
* A route takes who is calling and what it needs through `Depends`, calls a service and returns its model. No logic.
* Every error of the service a caller can cause becomes an `HTTPException` here.
* Default: a list that can grow without limit is paged.
