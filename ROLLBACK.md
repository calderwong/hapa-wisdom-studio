# Rollback

This implementation has not been installed into the live Studio database or
service. Rollback is therefore the Git revert of the implementation commit plus
removal of any disposable pilot database.

If deployed later, stop writers, take an online backup, revert the application,
and restore the pre-deployment database only if the older application cannot
tolerate the additive tables. The new schema is otherwise additive and existing
contracts do not query it. Do not drop memory tables from a shared database:
they are append-only evidence. Archive or restore the whole database under the
operator's retention policy.
