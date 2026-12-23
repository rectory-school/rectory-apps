#!/usr/bin/env bash
# Shows a pull request the screenshots from its end-to-end tests.
#
# GitHub has no API for attaching images to a comment, so they are committed to
# the "screenshots" branch, which shares no history with the code, and one comment
# on the pull request is kept pointing at the latest ones.
#
# Usage: publish-screenshots.sh <directory of PNGs>
# Needs GH_TOKEN, GITHUB_REPOSITORY, PR_NUMBER and HEAD_SHA.
set -euo pipefail

images=$(cd "$1" && pwd)
branch=screenshots
marker='<!-- e2e-screenshots -->'
work=$(mktemp -d)

cd "$work"
git init -q
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git remote add origin "https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"

publish() {
  if git ls-remote --exit-code --heads origin "$branch" >/dev/null; then
    git fetch -q --depth 1 origin "$branch"
    git checkout -q -f -B "$branch" FETCH_HEAD
  else
    git checkout -q --orphan "$branch"
  fi

  rm -rf "pr-$PR_NUMBER"
  mkdir "pr-$PR_NUMBER"
  cp "$images"/*.png "pr-$PR_NUMBER/"
  git add -A
  git diff --cached --quiet || git commit -qm "Screenshots for #$PR_NUMBER at ${HEAD_SHA::7}"
  git push -q origin "HEAD:$branch"
}

# Another pull request's run can push in between, so try again from its commit
publish || publish || publish

# Pinned to the commit, so that GitHub doesn't show a cached older image
base="https://raw.githubusercontent.com/$GITHUB_REPOSITORY/$(git rev-parse HEAD)/pr-$PR_NUMBER"

{
  echo "$marker"
  echo "### Screenshots"
  echo
  echo "From the end-to-end tests at ${HEAD_SHA::7}. Select one to see it full size."
  echo
  echo "<table>"
  column=0
  for path in "pr-$PR_NUMBER"/*.png; do
    file=${path##*/}
    name=${file%.png}
    [ $((column % 3)) -eq 0 ] && echo "<tr>"
    echo "<td valign=\"top\">${name##*--}<br><a href=\"$base/$file\"><img src=\"$base/$file\" width=\"260\"></a></td>"
    [ $((column % 3)) -eq 2 ] && echo "</tr>"
    column=$((column + 1))
  done
  [ $((column % 3)) -ne 0 ] && echo "</tr>"
  echo "</table>"
} >comment.md

existing=$(gh api --paginate "repos/$GITHUB_REPOSITORY/issues/$PR_NUMBER/comments" \
  --jq ".[] | select(.user.login == \"github-actions[bot]\" and (.body | startswith(\"$marker\"))) | .id" | head -n 1)

if [ -n "$existing" ]; then
  gh api --silent -X PATCH "repos/$GITHUB_REPOSITORY/issues/comments/$existing" -F body=@comment.md
else
  gh api --silent "repos/$GITHUB_REPOSITORY/issues/$PR_NUMBER/comments" -F body=@comment.md
fi
