from typing import Optional

import strawberry
from sqlalchemy.ext.asyncio import AsyncSession
from app.graphql.types.post import PostType
from app.core.deps import get_current_user_id
from app.services.comment import CommentService
from app.graphql.types.comment import (
    Comment as CommentType,
    CommentMutationResponse,
    DeleteCommentResponse,
    UpdateCommentInput,
)
from app.graphql.subscriptions.comment import (
    CommentEvent,
    CommentUpdatedEvent,
    CommentDeletedEvent,
    CommentDeletedPayload,
)


def _post_visible_to(post, viewer_id: Optional[int]) -> Optional[PostType]:
    """
    留言附帶的文章：只有看得到這篇文章的人才拿得到，否則是 None。

    文章可能在留言之後被取消發布或刪除；留言者仍然可以編輯自己的留言，
    但不能藉由回傳的 comment.post 讀到草稿的標題與內容。
    用 from_columns 而不是直接傳 ORM 物件：ORM 的 Post 沒有 PostType 的欄位（excerpt 等），查詢時會出錯。
    """
    return PostType.from_columns(post) if post.is_visible_to(viewer_id) else None


@strawberry.type
class CommentMutation:
    
    @strawberry.mutation
    async def add_comment(
        self,
        post_id: strawberry.ID,
        content: str,
        info: strawberry.Info
    ) -> CommentType:
        """新增評論到文章"""
        # 獲取當前用戶
        user_id = await get_current_user_id(info)
        if not user_id:
            raise Exception("需要登入才能評論")
        
        # 獲取資料庫連接
        db: AsyncSession = info.context.get("db_session")
        
        try:
            # 創建評論
            comment = await CommentService.create_comment(
                db=db,
                post_id=int(post_id),
                content=content,
                user_id=user_id
            )
            
            # 發送即時通知給訂閱者。訂閱者可能是任何人，事件裡的 post 只在文章公開時附上；
            # 頻道用資料庫裡的 post_id，而不是客戶端傳來的字串（" 7"、"07" 都是文章 7，卻會發到不同頻道）
            await CommentEvent.publish(
                str(comment.post_id),
                CommentType.from_model(comment, post=_post_visible_to(comment.post, None)),
            )

            return CommentType.from_model(comment, post=_post_visible_to(comment.post, user_id))
            
        except ValueError as e:
            raise Exception(str(e))
        except Exception as e:
            raise Exception("創建評論失敗，請稍後再試") from e
    
    @strawberry.mutation
    async def delete_comment(
        self,
        comment_id: strawberry.ID,
        info: strawberry.Info
    ) -> DeleteCommentResponse:
        """刪除評論"""
        # 獲取當前用戶
        user_id = await get_current_user_id(info)
        if not user_id:
            raise Exception("需要登入才能刪除評論")
        
        # 獲取資料庫連接
        db: AsyncSession = info.context.get("db_session")
        
        try:
            # 刪除評論（軟刪除）
            comment = await CommentService.delete_comment(
                db=db,
                comment_id=int(comment_id),
                user_id=user_id
            )

            # 發送即時通知給訂閱者；留言數由伺服器計算絕對值，避免前端各自 -1 造成不同步
            total_comments = await CommentService.get_comment_count(db, comment.post_id)
            await CommentDeletedEvent.publish(
                str(comment.post_id),
                CommentDeletedPayload(
                    comment_id=str(comment.id),
                    post_id=str(comment.post_id),
                    total_comments=total_comments,
                    post=_post_visible_to(comment.post, None),
                ),
            )

            return DeleteCommentResponse(
                success=True,
                message="評論已成功刪除",
                # 前端的快取據此移除留言、更新文章的留言數
                deleted_id=strawberry.ID(str(comment.id)),
                post=_post_visible_to(comment.post, user_id),
            )
            
        except ValueError as e:
            raise Exception(str(e))
        except PermissionError as e:
            raise Exception(str(e))
        except Exception as e:
            raise Exception("刪除評論失敗，請稍後再試") from e

    @strawberry.mutation
    async def update_comment(
        self,
        comment_id: strawberry.ID,
        input: UpdateCommentInput,
        info: strawberry.Info
    ) -> CommentMutationResponse:
        """編輯評論 - 只有評論作者可以編輯"""
        # 獲取當前用戶
        user_id = await get_current_user_id(info)
        if not user_id:
            raise Exception("需要登入才能編輯評論")

        # 獲取資料庫連接
        db: AsyncSession = info.context.get("db_session")

        try:
            # 編輯評論
            comment = await CommentService.update_comment(
                db=db,
                comment_id=int(comment_id),
                content=input.content,
                user_id=user_id
            )

            # 發送即時通知給訂閱者（事件裡的 post 只在文章公開時附上）
            await CommentUpdatedEvent.publish(
                str(comment.post_id),
                CommentType.from_model(comment, post=_post_visible_to(comment.post, None)),
            )

            return CommentMutationResponse(
                success=True,
                message="評論已成功編輯",
                comment=CommentType.from_model(comment, post=_post_visible_to(comment.post, user_id))
            )

        except ValueError as e:
            raise Exception(str(e))
        except PermissionError as e:
            raise Exception(str(e))
        except Exception as e:
            raise Exception("編輯評論失敗，請稍後再試") from e