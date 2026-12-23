#!/usr/bin/env bash
# Shows a pull request the screenshots from its end-to-end tests.
#
# GitHub has no API for attaching images to a comment, so each pull request gets a
# pre-release of its own to hold them, which keeps them out of the git history.
# One comment on the pull request points at the latest ones.
#
# Usage: pr-screenshots.sh publish <directory of PNGs>   (also needs HEAD_SHA)
#        pr-screenshots.sh remove                        (once it is closed)
# Needs GH_TOKEN, GITHUB_REPOSITORY and PR_NUMBER.
set -euo pipefail

export GH_REPO=$GITHUB_REPOSITORY
tag="screenshots-pr-$PR_NUMBER"
marker='<!-- e2e-screenshots -->'
work=$(mktemp -d)

# The ID of the comment this script made earlier, if it has made one
comment_id() {
  gh api --paginate "repos/$GH_REPO/issues/$PR_NUMBER/comments" \
    --jq ".[] | select(.user.login == \"github-actions[bot]\" and (.body | startswith(\"$marker\"))) | .id" | head -n 1
}

create_release() {
  local tree commit
  # A release needs a tag. This one goes on an empty commit of its own, as a tag
  # on main would be taken for the last deploy when writing its release notes.
  tree=$(gh api "repos/$GH_REPO/git/trees" --jq .sha \
    -f 'tree[][path]=README.md' -f 'tree[][mode]=100644' -f 'tree[][type]=blob' \
    -f 'tree[][content]=Holds the screenshots of a pull request.')
  commit=$(gh api "repos/$GH_REPO/git/commits" --jq .sha \
    -f message="Screenshots for #$PR_NUMBER" -f tree="$tree")

  gh release create "$tag" --target "$commit" --prerelease --latest=false \
    --title "Screenshots for #$PR_NUMBER" \
    --notes "Images for #$PR_NUMBER, deleted when it is closed."
}

publish() {
  local images=$1 short=${HEAD_SHA::7} path name existing column=0

  # A run that finishes late mustn't bring back what closing it removed
  if [ "$(gh api "repos/$GH_REPO/pulls/$PR_NUMBER" --jq .state)" != open ]; then
    return
  fi

  gh release view "$tag" >/dev/null 2>&1 || create_release

  # The commit is in each name, so that an older image is never shown from cache
  for path in "$images"/*.png; do
    name=$(basename "$path" .png)
    cp "$path" "$work/$name-$short.png"
  done
  gh release upload "$tag" "$work"/*.png --clobber

  {
    echo "$marker"
    echo "### Screenshots"
    echo
    echo "From the end-to-end tests at $short. Select one to see it full size."
    echo
    echo "<table>"
    for path in "$work"/*.png; do
      name=$(basename "$path")
      url="https://github.com/$GH_REPO/releases/download/$tag/$name"
      label=${name%-"$short".png}
      [ $((column % 3)) -eq 0 ] && echo "<tr>"
      echo "<td valign=\"top\">${label##*--}<br><a href=\"$url\"><img src=\"$url\" width=\"260\"></a></td>"
      [ $((column % 3)) -eq 2 ] && echo "</tr>"
      column=$((column + 1))
    done
    [ $((column % 3)) -ne 0 ] && echo "</tr>"
    echo "</table>"
  } >"$work/comment.md"

  existing=$(comment_id)
  if [ -n "$existing" ]; then
    gh api --silent -X PATCH "repos/$GH_REPO/issues/comments/$existing" -F body=@"$work/comment.md"
  else
    gh api --silent "repos/$GH_REPO/issues/$PR_NUMBER/comments" -F body=@"$work/comment.md"
  fi

  # Now that nothing points at them
  gh release view "$tag" --json assets --jq '.assets[].name' |
    { grep -v -- "-$short\.png$" || true; } |
    while read -r name; do
      gh release delete-asset "$tag" "$name" --yes
    done
}

remove() {
  local existing

  if gh release view "$tag" >/dev/null 2>&1; then
    gh release delete "$tag" --cleanup-tag --yes
  fi

  existing=$(comment_id)
  if [ -n "$existing" ]; then
    gh api --silent -X PATCH "repos/$GH_REPO/issues/comments/$existing" \
      -f body="$marker
The screenshots were deleted when this pull request was closed."
  fi
}

case "$1" in
  publish) publish "$2" ;;
  remove) remove ;;
  *) echo "Unknown command: $1" >&2 && exit 2 ;;
esac
