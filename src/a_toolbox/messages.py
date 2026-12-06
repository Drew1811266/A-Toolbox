"""Retain the source template of a formatted setup hint for the offline UI."""


class Message(str):
    def __new__(cls, template: str, **values: str):
        message = super().__new__(cls, template.format(**values))
        message.template = template
        message.values = values
        return message
