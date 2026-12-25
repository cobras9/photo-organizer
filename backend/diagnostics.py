"""Attach structured JSON error responses and bounded diagnostic log to FastAPI."""
import json,logging,traceback,uuid,threading
from collections import deque
from datetime import datetime,timezone
from fastapi import Request
from fastapi.responses import JSONResponse

log=logging.getLogger('photo_organizer.diagnostics')
recent=deque(maxlen=100)
mutex=threading.Lock()

def install(app):
    if getattr(app.state,'diagnostics_installed',False):return
    app.state.diagnostics_installed=True

    @app.middleware('http')
    async def diagnostic_errors(request:Request,call_next):
        request_id=uuid.uuid4().hex[:12]
        try:
            response=await call_next(request)
            response.headers['X-Request-ID']=request_id
            return response
        except Exception as exc:
            # Do not leak stack traces or filesystem details in HTTP responses.
            entry={'time':datetime.now(timezone.utc).isoformat(),'request_id':request_id,
                   'method':request.method,'path':request.url.path,'error_type':type(exc).__name__,
                   'message':str(exc)[:600],'traceback':traceback.format_exc()[-5000:]}
            with mutex:recent.appendleft(entry)
            log.exception('Request %s %s %s failed (%s)',request_id,request.method,request.url.path,type(exc).__name__)
            return JSONResponse(status_code=500,content={
                'error':{'code':'INTERNAL_SERVER_ERROR','message':'Server error. Check the Windows server console.',
                         'request_id':request_id,'method':request.method,'path':request.url.path}},
                headers={'X-Request-ID':request_id})

    @app.get('/api/diagnostics/health')
    def diagnostics_health():
        return {'ok':True,'message':'Diagnostics enabled'}
