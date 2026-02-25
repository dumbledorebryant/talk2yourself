# Import all models here so that Alembic's autogenerate can discover them
# when it introspects Base.metadata.
from app.models.conversation import Conversation, Message  # noqa: F401
from app.models.emotion import EmotionRecord  # noqa: F401
from app.models.report import Report  # noqa: F401
from app.models.subscription import Subscription  # noqa: F401
from app.models.user import User  # noqa: F401
