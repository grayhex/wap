# PyS60
import appuifw
import random

while True:
    appuifw.note(u"D6: %d" % random.randint(1, 6), "info")
    if not appuifw.query(u"Roll again?", "query"):
        break
