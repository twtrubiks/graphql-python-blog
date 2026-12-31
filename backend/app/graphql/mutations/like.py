import strawberry
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.deps import get_current_user_id
from app.services.like import LikeService
from app.graphql.types.like import LikeMutationResponse
from app.graphql.types.post import PostType
from app.models.post import Post


@strawberry.type
class LikeMutation:
    
    @strawberry.mutation
    async def like_post(
        self,
        post_id: strawberry.ID,
        info: strawberry.Info
    ) -> LikeMutationResponse:
        """按讚文章"""
        # 獲取當前用戶
        user_id = await get_current_user_id(info)
        if not user_id:
            raise Exception("需要登入才能按讚")
        
        # 獲取資料庫連接
        db: AsyncSession = info.context.get("db_session")
        
        try:
            # 執行按讚
            success, message = await LikeService.like_post(
                db=db,
                post_id=int(post_id),
                user_id=user_id
            )
            
            # 一併回傳文章：likesCount、isLiked 由 PostType 的 resolver 重新查，是寫入後的最新狀態。
            # 前端靠它更新快取；即使 success 為 False（例如另一個分頁已經按過讚）也能把畫面校正回來。
            # from_columns 不碰 author、tags 等關聯，不會觸發 async 環境不允許的延遲載入
            post = await db.get(Post, int(post_id))
            return LikeMutationResponse(
                success=success,
                message=message,
                # 文章公開時按讚、之後被改回草稿的人可以收回讚，但不能藉此讀到草稿
                post=PostType.from_columns(post) if post.is_visible_to(user_id) else None,
            )
            
        except ValueError as e:
            raise Exception(str(e))
        except Exception as e:
            raise Exception("按讚失敗，請稍後再試") from e
    
    @strawberry.mutation
    async def unlike_post(
        self,
        post_id: strawberry.ID,
        info: strawberry.Info
    ) -> LikeMutationResponse:
        """取消按讚"""
        # 獲取當前用戶
        user_id = await get_current_user_id(info)
        if not user_id:
            raise Exception("需要登入才能取消按讚")
        
        # 獲取資料庫連接
        db: AsyncSession = info.context.get("db_session")
        
        try:
            # 執行取消按讚
            success, message = await LikeService.unlike_post(
                db=db,
                post_id=int(post_id),
                user_id=user_id
            )
            
            # 一併回傳文章：likesCount、isLiked 由 PostType 的 resolver 重新查，是寫入後的最新狀態。
            # 前端靠它更新快取；即使 success 為 False（例如另一個分頁已經按過讚）也能把畫面校正回來。
            # from_columns 不碰 author、tags 等關聯，不會觸發 async 環境不允許的延遲載入
            post = await db.get(Post, int(post_id))
            return LikeMutationResponse(
                success=success,
                message=message,
                # 文章公開時按讚、之後被改回草稿的人可以收回讚，但不能藉此讀到草稿
                post=PostType.from_columns(post) if post.is_visible_to(user_id) else None,
            )
            
        except ValueError as e:
            raise Exception(str(e))
        except Exception as e:
            raise Exception("取消按讚失敗，請稍後再試") from e