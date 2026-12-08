"""业务提问桥接：问题与答案落盘，只有工作流向所属 OpenCode 会话回传答案。"""

import asyncio
import json
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Answer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    option_id: int | None = Field(default=None, ge=0)
    custom_text: str | None = Field(default=None, min_length=1, max_length=20000)

    # 输入选择或自由文本；输出唯一有效答案，拒绝空白和混合提交。
    @model_validator(mode='after')
    def exclusive(self):
        if (self.option_id is None) == (self.custom_text is None):
            raise ValueError('每题必须且只能选择一个选项或输入自定义文本')
        if self.custom_text is not None:
            self.custom_text = self.custom_text.strip()
            if not self.custom_text:
                raise ValueError('自定义答案不能为空白')
        return self


class InteractionReply(BaseModel):
    model_config = ConfigDict(extra='forbid')
    answers: list[Answer] = Field(min_length=1, max_length=20)


# 输入公开问题和用户答案；输出按问题顺序排列的 OpenCode 答案，选项按索引映射到原始标签。
def validate_answers(interaction, answers):
    questions = interaction['questions']
    if len(answers) != len(questions):
        raise ValueError('答案数量必须与问题数量一致')
    result = []
    for question, answer in zip(questions, answers):
        parsed = Answer.model_validate(answer)
        if parsed.option_id is not None:
            if parsed.option_id >= len(question['options']):
                raise ValueError('选项不存在')
            text = question['options'][parsed.option_id]['label']
        else:
            if not question['allow_custom']:
                raise ValueError('该问题不接受自定义文本')
            text = parsed.custom_text
        result.append([text])
    return result


# 输入原生问题、任务状态和连接；等待持久化答案，回传成功后恢复会话。
async def handle_question(progress, properties, client, directory):
    identifier = properties['id']
    questions = []
    for question in properties['questions']:
        if question.get('multiple'):
            raise ValueError('当前交互仅支持单选问题')
        questions.append({'question': question['question'], 'header': question.get('header', ''),
                          'options': question['options'], 'allow_custom': question.get('custom', True)})
    if not 1 <= len(questions) <= 20:
        raise ValueError('问题数量必须为 1–20')
    previous = progress.store.progress(progress.task_id).get('interactions', {}).get(identifier)
    if previous and previous['status'] == 'resolved':
        return
    if not previous:
        progress.emit('interaction_requested', {'interaction_id': identifier, 'kind': 'question',
                                               'role': 'codeguard', 'questions': questions})
    while True:
        current = progress.store.progress(progress.task_id)
        interaction = current['interactions'][identifier]
        if interaction['status'] == 'answered':
            break
        await asyncio.sleep(0.25)
    response = await client.client.post(f'/question/{quote(identifier, safe="")}/reply',
                                       params={'directory': directory}, json={'answers': interaction['answers']})
    response.raise_for_status()
    progress.emit('interaction_resolved', {'interaction_id': identifier})


# 输入角色原始 SSE；输出原生问题属性，其他事件返回 None。
def question_properties(frame):
    if not frame.startswith('event: question.asked\n'):
        return None
    return json.loads(frame.split('data: ', 1)[1])['properties']
