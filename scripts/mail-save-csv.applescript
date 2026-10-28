-- Mail rule action: saves CSV attachments from the matched emails into the fintrack inbox.
-- __INBOX__ is filled in by scripts/install-mail-rule.sh.
on perform mail action with messages theMessages for rule theRule
	set inboxDir to POSIX file "__INBOX__/" as text
	tell application "Mail"
		repeat with theMessage in theMessages
			repeat with theAttachment in (mail attachments of theMessage)
				set fileName to name of theAttachment
				if fileName ends with ".csv" or fileName ends with ".CSV" then
					save theAttachment in (inboxDir & fileName)
				end if
			end repeat
		end repeat
	end tell
end perform mail action with messages
