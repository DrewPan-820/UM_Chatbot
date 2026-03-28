"""
chat_api.urls
~~~~~~~~~~~~~

chat_api 应用的 URL 路由配置。
所有路径均挂载在 ``/api/`` 前缀下（由 core_server.urls 负责）。
"""

from django.urls import path

from chat_api.views import (
    AdminKnowledgeDocumentDetailView,
    AdminKnowledgeDocumentsView,
    AdminProfileJobsView,
    ChatHistoryView,
    ChatHistoryManageView,
    ChatResumeView,
    ChatSessionsView,
    ChatView,
    FileUploadView,
    HealthView,
    LoginView,
    LogoutView,
    MeView,
    MemoryView,
    ProfileConfirmView,
    ProfileMeView,
    ProfileMyJobsView,
    ProfileParseView,
    ProfileVersionsView,
    ProfileUploadView,
    RegisterView,
)

app_name: str = "chat_api"

urlpatterns: list = [
    # POST /api/auth/register —— 注册
    path("auth/register", RegisterView.as_view(), name="register"),
    # POST /api/auth/login —— 登录
    path("auth/login", LoginView.as_view(), name="login"),
    # POST /api/auth/logout —— 退出登录
    path("auth/logout", LogoutView.as_view(), name="logout"),
    # GET /api/auth/me —— 获取当前用户
    path("auth/me", MeView.as_view(), name="me"),
    # GET  /api/health  —— 健康检查（轻量，秒回）
    path("health", HealthView.as_view(), name="health"),
    # POST /api/chat    —— 聊天问答接口
    path("chat", ChatView.as_view(), name="chat"),
    # POST /api/chat/resume —— 恢复被 Human-in-the-Loop 暂停的 Agent 执行
    path("chat/resume", ChatResumeView.as_view(), name="chat-resume"),
    # GET /api/chat/sessions —— 当前用户的会话列表
    path("chat/sessions", ChatSessionsView.as_view(), name="chat-sessions"),
    # GET /api/chat/history/{session_id} —— 指定会话的聊天历史
    path("chat/history/<str:session_id>", ChatHistoryView.as_view(), name="chat-history"),
    # DELETE /api/chat/history —— 清空当前用户聊天历史（短期记忆）
    path("chat/history", ChatHistoryManageView.as_view(), name="chat-history-manage"),
    # GET/DELETE /api/memory —— 用户长期记忆管理
    path("memory", MemoryView.as_view(), name="memory"),
    # POST /api/upload  —— 文档上传接口
    path("upload", FileUploadView.as_view(), name="upload"),
    # POST /api/profile/upload —— 用户个人文件上传
    path("profile/upload", ProfileUploadView.as_view(), name="profile-upload"),
    # POST /api/profile/parse/{job_id} —— 解析用户上传文件
    path("profile/parse/<uuid:job_id>", ProfileParseView.as_view(), name="profile-parse"),
    # POST /api/profile/confirm —— 用户确认画像并入库
    path("profile/confirm", ProfileConfirmView.as_view(), name="profile-confirm"),
    # GET/PUT /api/profile/me —— 获取或更新当前用户画像
    path("profile/me", ProfileMeView.as_view(), name="profile-me"),
    # GET /api/profile/versions —— 用户画像版本历史
    path("profile/versions", ProfileVersionsView.as_view(), name="profile-versions"),
    # GET /api/profile/jobs —— 当前用户解析任务列表
    path("profile/jobs", ProfileMyJobsView.as_view(), name="profile-jobs"),
    # GET /api/admin/profile-jobs —— 管理员查看画像解析任务
    path("admin/profile-jobs", AdminProfileJobsView.as_view(), name="admin-profile-jobs"),
    # GET /api/admin/kb/documents —— 管理员查看知识库文档
    path("admin/kb/documents", AdminKnowledgeDocumentsView.as_view(), name="admin-kb-documents"),
    # DELETE /api/admin/kb/documents/{doc_id} —— 删除指定知识库文档
    path("admin/kb/documents/<str:doc_id>", AdminKnowledgeDocumentDetailView.as_view(), name="admin-kb-document-detail"),
    # POST /api/admin/kb/documents/{doc_id}/rebuild —— 重建指定知识库文档向量
    path("admin/kb/documents/<str:doc_id>/rebuild", AdminKnowledgeDocumentDetailView.as_view(), name="admin-kb-document-rebuild"),
]
