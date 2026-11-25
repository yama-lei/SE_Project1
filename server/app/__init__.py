"""多人共享记账后端包。

分层（对应实验二 component.puml）：
表现层 -> app.main / app.routers.*
业务模块 -> routers 各文件
公共服务 -> app.perm / app.services / app.deps
数据层 -> app.db / app.models
"""
