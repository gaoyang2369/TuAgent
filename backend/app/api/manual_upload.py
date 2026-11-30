from fastapi.routing import APIRoute
from starlette.formparsers import MultiPartException, MultiPartParser

from app.core.errors import AppError


class PDFParser(MultiPartParser):
    """Bound file spooling while the multipart stream is arriving."""

    def __init__(self, request, file_limit):
        self.file_limit = file_limit
        self.size = 0
        super().__init__(
            request.headers, self.bounded_stream(request), max_files=1, max_fields=12
        )

    async def bounded_stream(self, request):
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > self.file_limit + 1024 * 1024:
                raise MultiPartException("上传请求超过大小上限")
            yield chunk

    def on_part_data(self, data, start, end):
        if self._current_part.file is not None:
            self.size += end - start
            if self.size > self.file_limit:
                raise MultiPartException("PDF 超过大小上限")
        super().on_part_data(data, start, end)


class ManualUploadRoute(APIRoute):
    def get_route_handler(self):
        endpoint = super().get_route_handler()

        async def handle(request):
            if (
                request.headers.get("content-type", "").split(";")[0].lower()
                != "multipart/form-data"
            ):
                raise AppError(
                    400, "VALIDATION_ERROR", "上传须使用 multipart/form-data"
                )
            parser = PDFParser(
                request, request.app.state.settings.max_manual_upload_bytes
            )
            try:
                form = await parser.parse()
            except MultiPartException as exc:
                raise AppError(400, "VALIDATION_ERROR", exc.message) from exc
            # FastAPI consumes the parsed form and keeps its typed OpenAPI declaration.
            request._form = form
            try:
                return await endpoint(request)
            finally:
                await form.close()

        return handle
