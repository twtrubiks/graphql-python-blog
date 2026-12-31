"""追蹤功能 GraphQL mutations"""
import strawberry
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user_id
from app.models.user import User
from app.services.follow import FollowService
from app.graphql.types.follow import FollowType, FollowResponse, UnfollowResponse
from app.graphql.types.user import UserType


@strawberry.type
class FollowMutation:
    """追蹤功能 mutations"""
    
    @strawberry.mutation
    async def follow_user(
        self,
        user_id: strawberry.ID,
        info: strawberry.Info
    ) -> FollowResponse:
        """追蹤用戶"""
        # 獲取當前用戶
        current_user_id = await get_current_user_id(info)
        if not current_user_id:
            return FollowResponse(success=False, message="Authentication required", follow=None)
        
        # 獲取資料庫連接
        session: AsyncSession = info.context.get("db_session")
        
        success, message, follow = await FollowService.follow_user(
            session=session,
            follower_id=current_user_id,
            followed_id=int(user_id)
        )
        
        follow_type = None
        if follow:
            # 轉換為 GraphQL 類型
            follow_type = FollowType(
                id=strawberry.ID(str(follow.id)),
                follower=UserType.from_orm(follow.follower),
                followed=UserType.from_orm(follow.followed),
                created_at=follow.created_at
            )
        return FollowResponse(success=success, message=message, follow=follow_type)
    
    @strawberry.mutation
    async def unfollow_user(
        self,
        user_id: strawberry.ID,
        info: strawberry.Info
    ) -> UnfollowResponse:
        """取消追蹤用戶"""
        # 獲取當前用戶
        current_user_id = await get_current_user_id(info)
        if not current_user_id:
            return UnfollowResponse(success=False, message="Authentication required")
        
        # 獲取資料庫連接
        session: AsyncSession = info.context.get("db_session")
        
        success, message = await FollowService.unfollow_user(
            session=session,
            follower_id=current_user_id,
            followed_id=int(user_id)
        )
        
        # 不論成功與否都回傳對方目前的狀態：畫面上的「追蹤中」可能已經過期
        # （例如在另一個分頁取消過），回傳的 user 可以把畫面校正回來
        user = await session.get(User, int(user_id))
        return UnfollowResponse(
            success=success,
            message=message,
            user=UserType.from_orm(user) if user else None,
        )