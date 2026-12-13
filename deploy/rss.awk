/^Name:/ { proc=$2 }
/^VmRSS:/ && proc != "sh" && proc != "awk" { rss+=$2 }
END { print service, rss }
