from django import template
register=template.Library()
@register.filter
def at(values,index):
    try:return values[int(index)]
    except (IndexError,TypeError,ValueError):return ''
