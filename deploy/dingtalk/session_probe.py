from core import valid_webhook
result=valid_webhook('https://oapi.dingtalk.com/robot/sendBySession?session=test-only')
print('SESSION_WEBHOOK_SUPPORTED='+str(result))
raise SystemExit(0 if result else 1)
