"""
chat_api.serializers
~~~~~~~~~~~~~~~~~~~~

定义 Chat API 的请求 / 响应数据结构。
使用 DRF Serializer 进行输入校验与输出序列化。

注：聊天响应改为 SSE 流式推送，不再使用 ChatResponseSerializer。
"""

from rest_framework import serializers


class ChatQuerySerializer(serializers.Serializer):
    """用户提问请求体。

    Attributes:
        question:     用户的提问文本（必填）。
        chat_history: 之前的对话历史，格式为 ``[{"role": "user"|"assistant", "content": "..."}]``。
        session_id:   会话标识符。
    """

    question = serializers.CharField(
        max_length=2000,
        help_text="用户的提问内容",
    )
    chat_history = serializers.ListField(
        child=serializers.DictField(),
        required=False,
        default=list,
        help_text="对话历史记录",
    )
    session_id = serializers.CharField(
        max_length=64,
        required=False,
        default="",
        allow_blank=True,
        help_text="会话 ID",
    )


class FileUploadResponseSerializer(serializers.Serializer):
    """文件上传成功响应体。"""

    message = serializers.CharField(help_text="操作结果描述")
    filename = serializers.CharField(help_text="上传的文件名")
    chunk_count = serializers.IntegerField(help_text="切分后的文档块数量")
    document_id = serializers.CharField(required=False, allow_blank=True)


class RegisterSerializer(serializers.Serializer):
    """注册请求体。"""

    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, write_only=True)
    role = serializers.ChoiceField(choices=["user", "admin"], default="user")
    admin_invite_code = serializers.CharField(
        required=False,
        allow_blank=True,
        write_only=True,
        default="",
    )


class LoginSerializer(serializers.Serializer):
    """登录请求体。"""

    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, write_only=True)


class ChatResumeSerializer(serializers.Serializer):
    """恢复被 interrupt 暂停的 Agent 图执行。"""

    session_id = serializers.CharField(
        max_length=64,
        help_text="被暂停的会话 ID",
    )
    user_choice = serializers.DictField(
        help_text="用户在冲突卡片中选择的最终字段值",
    )


class ProfileConfirmSerializer(serializers.Serializer):
    """用户确认画像请求体。"""

    job_id = serializers.UUIDField()
    profile = serializers.DictField()


class ProfileUpdateSerializer(serializers.Serializer):
    """手动更新用户画像请求体。"""

    profile = serializers.DictField()
    source = serializers.CharField(
        required=False,
        allow_blank=True,
        default="manual_edit",
    )
